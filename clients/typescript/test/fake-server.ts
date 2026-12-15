import { createServer, type IncomingMessage, type Server as HttpServer } from "node:http";
import type { AddressInfo } from "node:net";
import { Server } from "@modelcontextprotocol/sdk/server/index.js";
import { StreamableHTTPServerTransport } from "@modelcontextprotocol/sdk/server/streamableHttp.js";
import { CallToolRequestSchema, ListToolsRequestSchema } from "@modelcontextprotocol/sdk/types.js";

export const GOOD_KEY = "hm_good";
export const LOCKED_KEY = "hm_locked";
/** Accepted, but the tool list keeps answering with the same next cursor. */
export const LOOPING_KEY = "hm_looping";
export const LOCKED_DETAIL = "this key is locked; ask an admin for a new one";
export const INSTRUCTIONS = "Fake server instructions.";

export interface Call {
  name: string;
  args: Record<string, unknown>;
}

const objectSchema = (properties: Record<string, unknown>, required: string[] = []) => ({
  type: "object",
  properties,
  required,
});

export const TOOLS = [
  { name: "hive_whoami", description: "who", inputSchema: objectSchema({}) },
  { name: "hive_search", description: "search", inputSchema: objectSchema({ query: { type: "string" } }, ["query"]) },
  { name: "hive_get", description: "get", inputSchema: objectSchema({ entry_id: { type: "string" } }) },
  { name: "hive_write", description: "write", inputSchema: objectSchema({ kind: { type: "string" } }) },
  { name: "hive_feedback", description: "feedback", inputSchema: objectSchema({ verdict: { type: "string" } }) },
];

const PAGE_SIZE = 2;

function toolPage(cursor: string | undefined, looping: boolean) {
  const start = Number(cursor ?? 0);
  const end = start + PAGE_SIZE;
  if (looping) return { tools: TOOLS.slice(0, PAGE_SIZE), nextCursor: String(PAGE_SIZE) };
  return { tools: TOOLS.slice(start, end), nextCursor: end < TOOLS.length ? String(end) : undefined };
}

function reply(body: unknown, isError = false) {
  return { content: [{ type: "text", text: JSON.stringify(body) }], isError };
}

/** What the fake does to the next calls, before it answers normally. */
export interface Trouble {
  /** Tool calls answered with this refusal envelope. */
  refusals: { code: string; times: number };
  /** Tool-call requests answered with this HTTP status, body and headers. */
  http: HttpTrouble;
  /** Calls to one tool answered with this HTTP status, after `delayMs`; status 0 drops the connection. */
  httpFor: Record<string, HttpTrouble & { delayMs: number }>;
  /** JSON-RPC methods the fake accepts and never answers. */
  stalled: string[];
}

interface HttpTrouble {
  times: number;
  status: number;
  body: unknown;
  headers: Record<string, string>;
}

export interface FakeHive {
  url: string;
  calls: Call[];
  trouble: Trouble;
  close(): Promise<void>;
}

function calm(): Trouble {
  return { refusals: { code: "", times: 0 }, http: { times: 0, status: 503, body: {}, headers: {} }, httpFor: {}, stalled: [] };
}

function bearer(req: IncomingMessage): string | undefined {
  return req.headers.authorization?.replace(/^Bearer /, "");
}

function build(calls: Call[], looping: boolean, trouble: Trouble): Server {
  const server = new Server(
    { name: "fake-hivemind", version: "0.0.0" },
    { capabilities: { tools: {} }, instructions: INSTRUCTIONS },
  );
  server.setRequestHandler(ListToolsRequestSchema, async ({ params }) => toolPage(params?.cursor, looping));
  server.setRequestHandler(CallToolRequestSchema, async ({ params }) => {
    const args = (params.arguments ?? {}) as Record<string, unknown>;
    calls.push({ name: params.name, args });
    if (trouble.refusals.times > 0 && params.name !== "hive_whoami") {
      trouble.refusals.times--;
      return reply({ error: { code: trouble.refusals.code, message: "try again" } });
    }
    switch (params.name) {
      case "hive_whoami":
        return reply({ key_kind: "agent", name: "fake-agent" });
      case "hive_search":
        return reply({ count: 1, hits: [{ id: "e1", summary: String(args.query) }] });
      case "hive_get":
        if (args.entry_id === "crash") {
          return { content: [{ type: "text", text: "Error executing tool hive_get" }], isError: true };
        }
        if (args.entry_id === "split") {
          return { content: [{ type: "text", text: '{"id":' }, { type: "text", text: '"split"}' }] };
        }
        if (args.entry_id === "list") {
          return reply([1, 2]);
        }
        return reply({ error: { code: "not_found", message: "no such entry" } });
      case "hive_write":
        return reply({ id: "e2", kind: args.kind });
      default:
        return reply({ ok: true });
    }
  });
  return server;
}

export async function startFakeHive(): Promise<FakeHive> {
  const calls: Call[] = [];
  const trouble = calm();
  const http: HttpServer = createServer((req, res) => {
    const key = bearer(req);
    if (trouble.http.times > 0 && req.method === "POST") {
      trouble.http.times--;
      const { status, body, headers } = trouble.http;
      res.writeHead(status, { "content-type": "application/json", ...headers }).end(JSON.stringify(body));
      return;
    }
    if (key !== GOOD_KEY && key !== LOOPING_KEY) {
      const error = key === LOCKED_KEY ? "key_locked" : "unauthorized";
      const detail = key === LOCKED_KEY ? LOCKED_DETAIL : "a key is required";
      res.writeHead(401, { "content-type": "application/json" }).end(JSON.stringify({ error, detail }));
      return;
    }
    const chunks: Buffer[] = [];
    req.on("data", (c: Buffer) => chunks.push(c));
    req.on("end", async () => {
      const body = chunks.length ? JSON.parse(Buffer.concat(chunks).toString()) : undefined;
      if (trouble.stalled.includes(body?.method)) return;
      const targeted = body?.method === "tools/call" ? trouble.httpFor[body.params.name] : undefined;
      if (targeted && targeted.times > 0) {
        targeted.times--;
        await new Promise((resolve) => setTimeout(resolve, targeted.delayMs));
        if (targeted.status === 0) {
          req.socket.destroy();
          return;
        }
        res.writeHead(targeted.status, { "content-type": "application/json", ...targeted.headers });
        res.end(JSON.stringify(targeted.body));
        return;
      }
      const transport = new StreamableHTTPServerTransport({ sessionIdGenerator: undefined, enableJsonResponse: true });
      const server = build(calls, key === LOOPING_KEY, trouble);
      res.on("close", () => void server.close());
      await server.connect(transport);
      await transport.handleRequest(req, res, body);
    });
  });
  await new Promise<void>((resolve) => http.listen(0, "127.0.0.1", resolve));
  const { port } = http.address() as AddressInfo;
  return {
    url: `http://127.0.0.1:${port}/mcp`,
    calls,
    trouble,
    close: () =>
      new Promise<void>((resolve) => {
        http.close(() => resolve());
        http.closeAllConnections();
      }),
  };
}
