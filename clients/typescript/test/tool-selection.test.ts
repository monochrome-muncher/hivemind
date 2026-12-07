import assert from "node:assert/strict";
import { after, before, describe, it } from "node:test";
import { Hivemind, READ_TOOLS } from "../dist/index.js";
import { aiSdkTools } from "../dist/ai-sdk.js";
import { GOOD_KEY, TOOLS, startFakeHive, type FakeHive } from "./fake-server.js";

let fake: FakeHive;
let hive: Hivemind;
before(async () => {
  fake = await startFakeHive();
  hive = await Hivemind.connect({ url: fake.url, apiKey: GOOD_KEY });
});
after(async () => {
  await hive.close();
  await fake.close();
});

const names = (tools: readonly { name: string }[]) => tools.map((t) => t.name);

describe("choosing the tools", () => {
  it("gives all tools by default", () => {
    assert.deepEqual(names(hive.selectedTools()), names(TOOLS));
  });

  it("keeps the server's order for include", () => {
    assert.deepEqual(names(hive.selectedTools({ include: ["hive_get", "hive_whoami"] })), ["hive_whoami", "hive_get"]);
  });

  it("applies exclude after include", () => {
    const chosen = hive.selectedTools({ include: ["hive_get", "hive_search"], exclude: ["hive_get"] });
    assert.deepEqual(names(chosen), ["hive_search"]);
  });

  it("refuses a name the server does not have", () => {
    assert.throws(() => hive.selectedTools({ exclude: ["hive_serch"] }), /hive_serch/);
  });

  it("selects the read tools with READ_TOOLS", () => {
    const chosen = names(hive.selectedTools({ include: READ_TOOLS.filter((n) => names(TOOLS).includes(n)) }));
    assert.ok(chosen.every((name) => (READ_TOOLS as readonly string[]).includes(name)));
    assert.ok(!(READ_TOOLS as readonly string[]).includes("hive_write"));
  });

  it("lets every format and the AI SDK adapter take the selection", () => {
    const only = { include: ["hive_search"] };
    assert.deepEqual(names(hive.anthropicTools(only)), ["hive_search"]);
    assert.deepEqual(
      hive.openaiTools(only).map((t) => t.function.name),
      ["hive_search"],
    );
    assert.deepEqual(names(hive.openaiResponsesTools(only)), ["hive_search"]);
    assert.deepEqual(Object.keys(aiSdkTools(hive, { exclude: ["hive_whoami"] })), names(TOOLS).slice(1));
    assert.equal(hive.tools.length, TOOLS.length);
  });

  it("marks deferred AI SDK tools for tool search", () => {
    const tools = aiSdkTools(hive, { defer: ["hive_feedback"] });
    assert.equal(tools.hive_feedback?.deferLoading, true);
    assert.equal(tools.hive_search?.deferLoading, undefined);
  });

  it("refuses to defer a tool that is not selected", () => {
    assert.throws(() => aiSdkTools(hive, { exclude: ["hive_feedback"], defer: ["hive_feedback"] }), /hive_feedback/);
  });
});
