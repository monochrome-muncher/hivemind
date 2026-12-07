import { generateText, jsonSchema, streamText, tool, type ModelMessage, type ToolSet } from "ai";
import type { Hivemind } from "./client.js";
import type { Conversation } from "./conversation.js";
import type { ToolSelection } from "./formats.js";

type GenerateTextOptions<TOOLS extends ToolSet> = Parameters<typeof generateText<TOOLS>>[0];
type GenerateTextResult<TOOLS extends ToolSet> = Awaited<ReturnType<typeof generateText<TOOLS>>>;
type StreamTextOptions<TOOLS extends ToolSet> = Parameters<typeof streamText<TOOLS>>[0];
type StreamTextResult<TOOLS extends ToolSet> = ReturnType<typeof streamText<TOOLS>>;

export interface AiSdkToolOptions extends ToolSelection {
  /** Tools the model sees only once the app's `toolSearch()` finds them (AI SDK 7.1 `deferLoading`). */
  defer?: readonly string[];
}

/** The hive_* tools as AI SDK tools; an error reply reaches the model as text, not as an exception. */
export function aiSdkTools(hive: Hivemind, options: AiSdkToolOptions = {}): ToolSet {
  const selected = hive.selectedTools(options);
  const names = new Set(selected.map((t) => t.name));
  const deferred = new Set(options.defer);
  const strays = [...deferred].filter((name) => !names.has(name));
  if (strays.length > 0) {
    throw new Error(`cannot defer a tool that is not selected: ${strays.sort().join(", ")}`);
  }
  return Object.fromEntries(
    selected.map((t) => [
      t.name,
      tool({
        description: t.description,
        inputSchema: jsonSchema(t.inputSchema as Parameters<typeof jsonSchema>[0]),
        execute: (input: unknown) => hive.runTool(t.name, (input ?? {}) as object),
        ...(deferred.has(t.name) ? { deferLoading: true } : {}),
      }),
    ]),
  );
}

export function systemPrompt(hive: Hivemind): string {
  return hive.instructions();
}

export interface RemindedResult<TOOLS extends ToolSet> {
  /** The task's result. */
  result: GenerateTextResult<TOOLS>;
  /** The reminder run's result, or `undefined` when no reminder was due. */
  reminderResult: GenerateTextResult<TOOLS> | undefined;
}

/**
 * `generateText`, then, if the end-of-task reminder is due, one more `generateText` with the
 * reminder as the next user message. Every tool call of every step is counted once, by its id.
 * A run that stopped for a tool approval or a result is not reminded: the reminder would abandon it.
 */
export async function generateTextWithReminder<TOOLS extends ToolSet>(
  conversation: Conversation,
  options: GenerateTextOptions<TOOLS>,
): Promise<RemindedResult<TOOLS>> {
  const result = await generateText(options);
  countToolCalls(conversation, result);
  if (awaitsToolResults(result)) {
    return { result, reminderResult: undefined };
  }
  const reminder = conversation.reminderDue();
  if (reminder === undefined) {
    return { result, reminderResult: undefined };
  }
  const reminderResult = await generateText(withReminder(options, result.responseMessages, reminder));
  countToolCalls(conversation, reminderResult);
  return { result, reminderResult };
}

export interface StreamedWithReminder<TOOLS extends ToolSet> {
  /** The task's stream, to consume as usual. */
  result: StreamTextResult<TOOLS>;
  /**
   * Once the task's stream is done: the reminder run's stream, or `undefined` when no reminder
   * was due. Calling it again returns the same promise.
   */
  reminder(): Promise<StreamTextResult<TOOLS> | undefined>;
}

/**
 * `streamText`, and a `reminder()` that, after the task, streams one more run with the
 * end-of-task reminder when it is due, by the rules of `generateTextWithReminder`.
 */
export function streamTextWithReminder<TOOLS extends ToolSet>(
  conversation: Conversation,
  options: StreamTextOptions<TOOLS>,
): StreamedWithReminder<TOOLS> {
  const result = streamText(options);
  let reminded: Promise<StreamTextResult<TOOLS> | undefined> | undefined;
  return { result, reminder: () => (reminded ??= streamReminder(conversation, options, result)) };
}

async function streamReminder<TOOLS extends ToolSet>(
  conversation: Conversation,
  options: StreamTextOptions<TOOLS>,
  result: StreamTextResult<TOOLS>,
): Promise<StreamTextResult<TOOLS> | undefined> {
  await result.consumeStream();
  const finished = { steps: await result.steps };
  countToolCalls(conversation, finished);
  if (awaitsToolResults(finished)) return undefined;
  const reminder = conversation.reminderDue();
  if (reminder === undefined) return undefined;
  const reminded = streamText(withReminder(options, await result.responseMessages, reminder));
  Promise.resolve(reminded.steps).then(
    (steps) => countToolCalls(conversation, { steps }),
    () => undefined,
  );
  return reminded;
}

/** The options again, with the task's messages and then the reminder as the prompt. */
function withReminder<OPTIONS extends object>(
  options: OPTIONS,
  responseMessages: readonly ModelMessage[],
  reminder: string,
): OPTIONS {
  const messages: ModelMessage[] = [...history(options), ...responseMessages, { role: "user", content: reminder }];
  const { prompt: _prompt, ...rest } = options as OPTIONS & { prompt?: unknown };
  return { ...rest, messages } as OPTIONS;
}

// A tool call without a result in the last step: an approval or an app-run tool is pending.
function awaitsToolResults(result: { steps: readonly StepCalls[] }): boolean {
  const last = result.steps.at(-1);
  if (!last) return false;
  const answered = new Set(last.toolResults.map((r) => r.toolCallId));
  return last.toolCalls.some((call) => !answered.has(call.toolCallId));
}

function history(options: object): ModelMessage[] {
  const { prompt, messages } = options as { prompt?: string | ModelMessage[]; messages?: ModelMessage[] };
  if (messages) return messages;
  if (typeof prompt === "string") return [{ role: "user", content: prompt }];
  return prompt ?? [];
}

interface StepCalls {
  toolCalls: readonly { toolName: string; toolCallId: string }[];
  toolResults: readonly { toolCallId: string }[];
}

function countToolCalls(conversation: Conversation, result: { steps: readonly StepCalls[] }): void {
  for (const step of result.steps) {
    for (const call of step.toolCalls) {
      conversation.countToolCall(call.toolName, call.toolCallId);
    }
  }
}
