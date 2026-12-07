import assert from "node:assert/strict";
import { after, before, describe, it } from "node:test";
import { jsonSchema, simulateReadableStream, stepCountIs, tool } from "ai";
import { MockLanguageModelV4 } from "ai/test";
import { Hivemind, REMINDER } from "../dist/index.js";
import { aiSdkTools, streamTextWithReminder } from "../dist/ai-sdk.js";
import { GOOD_KEY, startFakeHive, type FakeHive } from "./fake-server.js";

let fake: FakeHive;
before(async () => {
  fake = await startFakeHive();
});
after(() => fake.close());

const connect = () => Hivemind.connect({ url: fake.url, apiKey: GOOD_KEY });

const usage = {
  inputTokens: { total: 1, noCache: 1, cacheRead: 0, cacheWrite: 0 },
  outputTokens: { total: 1, text: 1, reasoning: 0 },
} as never;

type Step = { call: string; input: object } | { text: string };

function streamingModel(steps: Step[]) {
  const prompts: unknown[] = [];
  const model = new MockLanguageModelV4({
    doStream: async (options) => {
      prompts.push(options.prompt);
      const step = steps.shift();
      assert.ok(step, "the model was called more often than scripted");
      const parts =
        "text" in step
          ? [
              { type: "text-start", id: "t" },
              { type: "text-delta", id: "t", delta: step.text },
              { type: "text-end", id: "t" },
              { type: "finish", finishReason: { unified: "stop", raw: "stop" }, usage },
            ]
          : [
              { type: "tool-call", toolCallId: `c${prompts.length}`, toolName: step.call, input: JSON.stringify(step.input) },
              { type: "finish", finishReason: { unified: "tool-calls", raw: "tool_use" }, usage },
            ];
      return { stream: simulateReadableStream({ chunks: [{ type: "stream-start", warnings: [] }, ...parts] as never[] }) };
    },
  });
  return { model, prompts };
}

const appTool = tool({ description: "an app tool", inputSchema: jsonSchema({ type: "object" }), execute: async () => "ok" });

async function text(stream: AsyncIterable<string>): Promise<string> {
  let all = "";
  for await (const part of stream) all += part;
  return all;
}

describe("streamTextWithReminder", () => {
  it("streams one more run with the reminder when it is due", async () => {
    await using hive = await connect();
    const conversation = hive.conversation({ minToolCalls: 2 });
    const { model, prompts } = streamingModel([
      { call: "hive_search", input: { query: "q" } },
      { call: "app_tool", input: {} },
      { text: "the answer" },
      { text: "nothing new" },
    ]);
    const { result, reminder } = streamTextWithReminder(conversation, {
      model,
      prompt: "the task",
      tools: { ...aiSdkTools(hive), app_tool: appTool },
      stopWhen: stepCountIs(5),
    });
    assert.equal(await text(result.textStream), "the answer");
    const reminded = await reminder();
    assert.ok(reminded);
    assert.equal(await text(reminded.textStream), "nothing new");
    assert.equal(conversation.toolCalls, 2);
    const sent = JSON.stringify(prompts.at(-1));
    assert.match(sent, /HIVEMIND: before finishing/);
    assert.match(sent, /the task/);
    assert.match(sent, /tool-result/);
    assert.equal(reminder(), reminder());
  });

  it("works when the app never read the task's stream", async () => {
    await using hive = await connect();
    const conversation = hive.conversation({ minToolCalls: 1 });
    const { model } = streamingModel([{ call: "app_tool", input: {} }, { text: "the answer" }, { text: "done" }]);
    const { reminder } = streamTextWithReminder(conversation, {
      model,
      prompt: "the task",
      tools: { app_tool: appTool },
      stopWhen: stepCountIs(5),
    });
    const reminded = await reminder();
    assert.equal(await text(reminded!.textStream), "done");
  });

  it("does not remind when the reminder is not due", async () => {
    await using hive = await connect();
    const conversation = hive.conversation({ minToolCalls: 5 });
    const { model } = streamingModel([{ call: "hive_search", input: { query: "q" } }, { text: "the answer" }]);
    const { result, reminder } = streamTextWithReminder(conversation, {
      model,
      prompt: "the task",
      tools: aiSdkTools(hive),
      stopWhen: stepCountIs(5),
    });
    await text(result.textStream);
    assert.equal(await reminder(), undefined);
    assert.equal(conversation.toolCalls, 1);
  });

  it("does not remind a run that ended waiting for a tool approval", async () => {
    await using hive = await connect();
    const conversation = hive.conversation({ minToolCalls: 1 });
    const { model } = streamingModel([{ call: "app_tool", input: {} }]);
    const needsApproval = tool({
      description: "needs approval",
      inputSchema: jsonSchema({ type: "object" }),
      needsApproval: true,
      execute: async () => "ok",
    });
    const { reminder } = streamTextWithReminder(conversation, {
      model,
      prompt: "the task",
      tools: { app_tool: needsApproval },
      stopWhen: stepCountIs(5),
    });
    assert.equal(await reminder(), undefined);
    assert.equal(conversation.reminderDue(), REMINDER);
  });
});
