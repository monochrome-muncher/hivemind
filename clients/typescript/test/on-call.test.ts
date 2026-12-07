import assert from "node:assert/strict";
import { after, afterEach, before, beforeEach, describe, it } from "node:test";
import { AuthenticationError, Hivemind, HivemindError, type ToolCall } from "../dist/index.js";
import { timing } from "../dist/retry.js";
import { GOOD_KEY, startFakeHive, type FakeHive } from "./fake-server.js";

let fake: FakeHive;
before(async () => {
  fake = await startFakeHive();
});
after(() => fake.close());

const realSleep = timing.sleep;
let heard: ToolCall[];
beforeEach(() => {
  heard = [];
  timing.sleep = async () => undefined;
});
afterEach(() => {
  timing.sleep = realSleep;
  fake.trouble.refusals.times = 0;
  fake.trouble.http.times = 0;
});

function connect(onCall: (call: ToolCall) => void = (call) => heard.push(call)): Promise<Hivemind> {
  return Hivemind.connect({ url: fake.url, apiKey: GOOD_KEY, onCall });
}

const summary = (call: ToolCall) => [call.name, call.outcome, call.code, call.attempts];

describe("onCall", () => {
  it("hears ok and refused calls", async () => {
    await using hive = await connect();
    await hive.search("deploys");
    await hive.runTool("hive_get", { entry_id: "missing" });
    await assert.rejects(hive.get("missing"), HivemindError);
    assert.deepEqual(heard.map(summary), [
      ["hive_whoami", "ok", undefined, 1],
      ["hive_search", "ok", undefined, 1],
      ["hive_get", "refused", "not_found", 1],
      ["hive_get", "refused", "not_found", 1],
    ]);
    assert.ok(heard.every((call) => call.durationMs >= 0));
  });

  it("counts every attempt of a retried call", async () => {
    await using hive = await connect();
    fake.trouble.refusals = { code: "fleet_busy", times: 2 };
    await hive.write("fact", "The billing service deploys on Fridays.");
    assert.deepEqual(summary(heard.at(-1)!), ["hive_write", "ok", undefined, 3]);
  });

  it("reports a thrown error with its code", async () => {
    await using hive = await connect();
    fake.trouble.http = { times: 1, status: 401, body: { error: "key_locked", detail: "locked" }, headers: {} };
    await assert.rejects(hive.search("deploys"), AuthenticationError);
    assert.deepEqual(summary(heard.at(-1)!), ["hive_search", "error", "key_locked", 1]);
  });

  it("does not fail the call when the hook throws", async () => {
    const warnings: string[] = [];
    const onWarning = (warning: Error) => warnings.push(warning.message);
    process.on("warning", onWarning);
    try {
      await using hive = await connect((call) => {
        if (call.name === "hive_search") throw new Error("metrics are down");
      });
      const hits = await hive.search("deploys");
      assert.equal(hits.count, 1);
      await new Promise((resolve) => setImmediate(resolve));
      assert.ok(warnings.some((message) => message.includes("metrics are down")));
    } finally {
      process.off("warning", onWarning);
    }
  });

  it("does not crash on an async hook that rejects", async () => {
    const warnings: string[] = [];
    const onWarning = (warning: Error) => warnings.push(warning.message);
    process.on("warning", onWarning);
    try {
      await using hive = await connect(async (call) => {
        if (call.name === "hive_search") throw new Error("metrics are down");
      });
      const hits = await hive.search("deploys");
      assert.equal(hits.count, 1);
      await new Promise((resolve) => setImmediate(resolve));
      assert.ok(warnings.some((message) => message.includes("metrics are down")));
    } finally {
      process.off("warning", onWarning);
    }
  });
});
