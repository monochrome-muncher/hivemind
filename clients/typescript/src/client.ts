import { randomUUID } from "node:crypto";
import { Client } from "@modelcontextprotocol/sdk/client/index.js";
import { StreamableHTTPClientTransport } from "@modelcontextprotocol/sdk/client/streamableHttp.js";
import { ErrorCode, McpError } from "@modelcontextprotocol/sdk/types.js";
import { Conversation, type ConversationOptions } from "./conversation.js";
import { HivemindError, refusal, rejectedKey } from "./errors.js";
import {
  selectTools,
  toAnthropic,
  toOpenAI,
  toOpenAIResponses,
  type AnthropicTool,
  type OpenAIResponsesTool,
  type OpenAITool,
  type ToolDefinition,
  type ToolSelection,
} from "./formats.js";
import { checkedRetries, DEFAULT_RETRIES, timing, waitBefore, worthRetrying, type HttpFailure } from "./retry.js";
import { COMPACTED, INSTRUCTIONS, REMINDER, VERSION } from "./text.js";
import { report, type OnCall, type ToolCall } from "./tool-calls.js";
import type {
  BatchFeedbackReply,
  CheckReply,
  Entries,
  Entry,
  EntryDetail,
  EntryKind,
  FeedbackOptions,
  FeedbackReply,
  GetOptions,
  ListOptions,
  ListReply,
  PinOptions,
  PinReply,
  PinnedOptions,
  PinnedReply,
  RegisterOptions,
  RegisterReply,
  Reply,
  SearchOptions,
  SearchReply,
  Verdict,
  WhoAmI,
  WriteOptions,
  WriteReply,
} from "./types.js";

export interface ConnectOptions {
  url?: string;
  apiKey?: string;
  /** How often a call that failed on a brief server error runs again (default 2, 0 for never). */
  retries?: number;
  /** Hears about every tool call, for the app's own metrics or tracing. */
  onCall?: OnCall;
}

/** How long connecting takes in all, and one call waits for its reply. */
export const limits = { connectMs: 30_000, replyMs: 300_000 };

const ASCII_WHITESPACE = " \t\r\n";

function trimAscii(text: string): string {
  let start = 0;
  let end = text.length;
  while (start < end && ASCII_WHITESPACE.includes(text.charAt(start))) start++;
  while (end > start && ASCII_WHITESPACE.includes(text.charAt(end - 1))) end--;
  return text.slice(start, end);
}
const DECIMAL_SECONDS = /^\d+(\.\d+)?$/;

function setting(value: string | undefined, variable: string): string {
  const resolved = trimAscii(value || process.env[variable] || "");
  if (!resolved) {
    throw new Error(`Hivemind needs ${variable} (or the matching connect option)`);
  }
  return resolved;
}

function apiKey(value: string | undefined): string {
  const key = setting(value, "HIVEMIND_API_KEY");
  if (!/^[\x21-\x7e]+$/.test(key)) {
    throw new Error("the API key must be visible ASCII characters without spaces");
  }
  return key;
}

async function within<T>(ms: number, work: Promise<T>): Promise<T> {
  let timer: NodeJS.Timeout | undefined;
  const expired = new Promise<never>((_, reject) => {
    timer = setTimeout(() => reject(new McpError(ErrorCode.RequestTimeout, "Request timed out")), ms);
  });
  try {
    return await Promise.race([work, expired]);
  } finally {
    clearTimeout(timer);
  }
}

function defined(args: Record<string, unknown>): Record<string, unknown> {
  return Object.fromEntries(Object.entries(args).filter(([, v]) => v !== undefined));
}

function errorText(code: string, message: string): string {
  return JSON.stringify({ error: { code, message } });
}

function parsed(text: string): unknown {
  try {
    return JSON.parse(text);
  } catch {
    return undefined;
  }
}

async function listAllTools(client: Client): Promise<ToolDefinition[]> {
  const tools: ToolDefinition[] = [];
  const seen = new Set<string>();
  let cursor: string | undefined;
  do {
    const page = await client.listTools({ cursor }, { timeout: limits.replyMs });
    for (const tool of page.tools) {
      tools.push({ name: tool.name, description: tool.description ?? "", inputSchema: tool.inputSchema });
    }
    cursor = page.nextCursor;
    if (cursor && seen.has(cursor)) {
      throw new HivemindError("invalid_reply", "the server repeated a tool list cursor");
    }
    if (cursor) seen.add(cursor);
  } while (cursor);
  return tools;
}

interface Failure {
  http: HttpFailure;
  detail: unknown;
}

async function failureOf(response: Response): Promise<Failure> {
  const body = (await response.json().catch(() => ({}))) as { error?: unknown; detail?: unknown } | null;
  const header = trimAscii(response.headers.get("retry-after") ?? "");
  const retryAfter = DECIMAL_SECONDS.test(header) ? Number(header) : Number.NaN;
  const http: HttpFailure = { status: response.status };
  if (typeof body?.error === "string") http.error = body.error;
  if (Number.isFinite(retryAfter)) http.retryAfter = retryAfter;
  return { http, detail: body?.detail };
}

const ATTEMPT_META = "hivemind/attempt";

/**
 * Remembers non-2xx answers, by attempt: the MCP SDK reports them only as a generic error.
 * Each tool call attempt carries its own id in `_meta`, so calls running at once on one client
 * never read each other's failures. Requests without one, such as the handshake, share one slot.
 */
class FailedResponse {
  private readonly seen = new Map<string | undefined, Promise<Failure>>();

  readonly fetch = async (url: string | URL, init?: RequestInit): Promise<Response> => {
    const response = await fetch(url, init);
    if (!response.ok) {
      this.seen.set(attemptOf(init?.body), failureOf(response.clone()));
    }
    return response;
  };

  /** The failure an attempt saw, once; a 401 throws `AuthenticationError`. */
  async take(attempt?: string): Promise<HttpFailure | undefined> {
    const seen = await this.seen.get(attempt);
    this.seen.delete(attempt);
    if (seen?.http.status === 401) {
      throw rejectedKey(seen.http.error, seen.detail);
    }
    return seen?.http;
  }

  drop(attempt: string): void {
    this.seen.delete(attempt);
  }
}

function attemptOf(body: RequestInit["body"]): string | undefined {
  if (typeof body !== "string") return undefined;
  const message = parsed(body) as { params?: { _meta?: Record<string, unknown> } } | undefined;
  const attempt = message?.params?._meta?.[ATTEMPT_META];
  return typeof attempt === "string" ? attempt : undefined;
}

export class Hivemind implements AsyncDisposable {
  private constructor(
    private readonly client: Client,
    private readonly responses: FailedResponse,
    private readonly retries: number,
    private readonly onCall: OnCall | undefined,
    readonly tools: readonly ToolDefinition[],
    private current: WhoAmI,
    private readonly abandoned?: AbortSignal,
  ) {}

  /** The key's standing from the last hive_whoami. */
  get whoami(): WhoAmI {
    return this.current;
  }

  static async connect(options: ConnectOptions = {}): Promise<Hivemind> {
    const url = setting(options.url, "HIVEMIND_MCP_URL");
    const retries = checkedRetries(options.retries ?? DEFAULT_RETRIES);
    const key = apiKey(options.apiKey);
    const client = new Client({ name: "hivemind-memory", version: VERSION });
    const responses = new FailedResponse();
    const transport = new StreamableHTTPClientTransport(new URL(url), {
      requestInit: { headers: { Authorization: `Bearer ${key}` } },
      fetch: responses.fetch,
    });
    const gaveUp = new AbortController();
    const handshake = async () => {
      await client.connect(transport);
      const tools = await listAllTools(client);
      const hive = new Hivemind(client, responses, retries, options.onCall, tools, {} as WhoAmI, gaveUp.signal);
      await hive.refreshWhoami();
      return hive;
    };
    try {
      return await within(limits.connectMs, handshake());
    } catch (error) {
      gaveUp.abort(error);
      await client.close().catch(() => undefined);
      await responses.take();
      throw error;
    }
  }

  async close(): Promise<void> {
    await this.client.close();
  }

  async [Symbol.asyncDispose](): Promise<void> {
    await this.close();
  }

  /** The reply text, after its retries; the `onCall` hook hears how it went. */
  private async callText(name: string, args: Record<string, unknown>): Promise<string> {
    const started = performance.now();
    const attempts = { made: 0 };
    const tell = (outcome: ToolCall["outcome"], code: string | undefined) => {
      const durationMs = performance.now() - started;
      report(this.onCall, { name, durationMs, outcome, code, attempts: attempts.made });
    };
    let reply: string;
    try {
      reply = await this.retrying(name, args, attempts);
    } catch (error) {
      if (!this.abandoned?.aborted) tell("error", error instanceof HivemindError ? error.code : undefined);
      throw error;
    }
    const code = refusal(parsed(reply))?.code;
    tell(code === undefined ? "ok" : "refused", code);
    return reply;
  }

  /** The reply text, once a brief server error has had its retries (ADR 0180). */
  private async retrying(name: string, args: Record<string, unknown>, attempts: { made: number }): Promise<string> {
    for (;;) {
      this.abandoned?.throwIfAborted();
      attempts.made++;
      const attemptId = randomUUID();
      let http: HttpFailure | undefined;
      try {
        const reply = await this.attempt(name, args, attemptId);
        this.responses.drop(attemptId);
        const code = refusal(parsed(reply))?.code;
        if (attempts.made > this.retries || !worthRetrying(name, { code })) {
          return reply;
        }
      } catch (error) {
        http = await this.responses.take(attemptId);
        if (attempts.made > this.retries || !worthRetrying(name, { http })) throw error;
      }
      await timing.sleep(waitBefore(attempts.made, http), this.abandoned);
    }
  }

  /** One call's reply text; a failed call that is not already the error envelope is wrapped. */
  private async attempt(name: string, args: Record<string, unknown>, attemptId: string): Promise<string> {
    const params = { name, arguments: args, _meta: { [ATTEMPT_META]: attemptId } };
    const result = await this.client.callTool(params, undefined, { timeout: limits.replyMs });
    const blocks = (result.content ?? []) as { type: string; text?: string }[];
    const text = blocks.map((b) => (b.type === "text" ? (b.text ?? "") : "")).join("");
    if (result.isError && !refusal(parsed(text))) {
      return errorText("tool_error", text || `${name} failed`);
    }
    return text;
  }

  async call(name: string, args: Record<string, unknown> = {}): Promise<Reply> {
    const reply = parsed(await this.callText(name, args));
    const error = refusal(reply);
    if (error) {
      throw error;
    }
    if (typeof reply !== "object" || reply === null || Array.isArray(reply)) {
      throw new HivemindError("invalid_reply", `${name} did not answer with a JSON object`);
    }
    return reply as Reply;
  }

  /** For model loops: the reply JSON text, and an error envelope as text rather than a throw. */
  async runTool(name: string, args: object | string = {}): Promise<string> {
    if (!this.tools.some((t) => t.name === name)) {
      return errorText("invalid_input", `unknown tool ${name}`);
    }
    let input: unknown = args;
    if (typeof args === "string") {
      input = args.trim() === "" ? {} : parsed(args);
      if (input === undefined) {
        return errorText("invalid_input", `arguments for ${name} are not valid JSON`);
      }
    }
    if (typeof input !== "object" || input === null || Array.isArray(input)) {
      return errorText("invalid_input", `arguments for ${name} must be a JSON object`);
    }
    return this.callText(name, input as Record<string, unknown>);
  }

  async refreshWhoami(): Promise<WhoAmI> {
    this.current = (await this.call("hive_whoami", {})) as unknown as WhoAmI;
    return this.current;
  }

  private typed<T>(name: string, args: Record<string, unknown>): Promise<T> {
    return this.call(name, defined(args)) as Promise<unknown> as Promise<T>;
  }

  search(query: string, options: SearchOptions = {}): Promise<SearchReply> {
    return this.typed("hive_search", { query, ...options });
  }

  /** One entry by id, or up to 10 at once when given a list of ids. */
  get(entryId: string, options?: GetOptions): Promise<EntryDetail>;
  get(entryIds: string[]): Promise<Entries>;
  get(entryId: string | string[], options: GetOptions = {}): Promise<EntryDetail | Entries> {
    const target = typeof entryId === "string" ? { entry_id: entryId } : { entry_ids: entryId };
    return this.typed("hive_get", { ...target, ...options });
  }

  list(options: ListOptions = {}): Promise<ListReply> {
    return this.typed("hive_list", { ...options });
  }

  pinned(options: PinnedOptions = {}): Promise<PinnedReply> {
    return this.typed("hive_pinned", { ...options });
  }

  /** Writes an entry; with `check: true` it stores nothing and reports what a write would. */
  write(kind: EntryKind, summary: string, options: WriteOptions & { check: true }): Promise<CheckReply>;
  write(kind: EntryKind, summary: string, options?: WriteOptions & { check?: false }): Promise<WriteReply>;
  write(kind: EntryKind, summary: string, options?: WriteOptions): Promise<WriteReply | CheckReply>;
  write(kind: EntryKind, summary: string, options: WriteOptions = {}): Promise<WriteReply | CheckReply> {
    return this.typed("hive_write", { kind, summary, ...options });
  }

  /** One verdict for an entry, or for up to 16 entries when given a list of ids. */
  feedback(entryId: string, verdict: Verdict, options?: FeedbackOptions): Promise<FeedbackReply>;
  feedback(entryIds: string[], verdict: Verdict, options?: FeedbackOptions): Promise<BatchFeedbackReply>;
  feedback(
    entryId: string | string[],
    verdict: Verdict,
    options: FeedbackOptions = {},
  ): Promise<FeedbackReply | BatchFeedbackReply> {
    const target = typeof entryId === "string" ? { entry_id: entryId } : { entry_ids: entryId };
    return this.typed("hive_feedback", { ...target, verdict, ...options });
  }

  /** Retracts an entry without replacing it; the reply is the withdrawn entry. */
  withdraw(entryId: string, reason?: string): Promise<Entry> {
    return this.typed("hive_withdraw", { entry_id: entryId, reason });
  }

  pin(entryId: string, options: PinOptions = {}): Promise<PinReply> {
    return this.typed("hive_pin", { entry_id: entryId, ...options });
  }

  register(name: string, options: RegisterOptions = {}): Promise<RegisterReply> {
    return this.typed("hive_register", { name, ...options });
  }

  /** The system-prompt text for an agent: the server's instructions, then the hivemind skill. */
  instructions(): string {
    return INSTRUCTIONS;
  }

  /** The end-of-task text. `Conversation.reminderDue()` says when to send it. */
  reminder(): string {
    return REMINDER;
  }

  /** The line to add after the app compacts or summarizes a conversation's context. */
  afterCompaction(): string {
    return COMPACTED;
  }

  /** Starts counting a new conversation's tool calls, for the end-of-task reminder. */
  conversation(options: ConversationOptions = {}): Conversation {
    return new Conversation(this, options);
  }

  /** The tools to give a model: `include` only those, then `exclude` these (ADR 0182). */
  selectedTools(selection: ToolSelection = {}): ToolDefinition[] {
    return selectTools(this.tools, selection);
  }

  anthropicTools(selection: ToolSelection = {}): AnthropicTool[] {
    return toAnthropic(this.selectedTools(selection));
  }

  /** The tools for OpenAI Chat Completions. */
  openaiTools(selection: ToolSelection = {}): OpenAITool[] {
    return toOpenAI(this.selectedTools(selection));
  }

  /** The tools for the OpenAI Responses API. */
  openaiResponsesTools(selection: ToolSelection = {}): OpenAIResponsesTool[] {
    return toOpenAIResponses(this.selectedTools(selection));
  }
}
