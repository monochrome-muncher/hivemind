import assert from "node:assert/strict";
import { after, afterEach, before, beforeEach, describe, it } from "node:test";
import { AuthenticationError, Hivemind, HivemindError } from "../dist/index.js";
import { limits } from "../dist/client.js";
import { timing, waitBefore, worthRetrying, type HttpFailure } from "../dist/retry.js";
import { GOOD_KEY, startFakeHive, type FakeHive } from "./fake-server.js";

let fake: FakeHive;
before(async () => {
  fake = await startFakeHive();
});
after(() => fake.close());

const realSleep = timing.sleep;
let waits: number[];
beforeEach(() => {
  waits = [];
  timing.sleep = async (ms: number) => {
    waits.push(ms);
  };
  fake.calls.length = 0;
});
afterEach(() => {
  timing.sleep = realSleep;
  fake.trouble.refusals.times = 0;
  fake.trouble.http.times = 0;
  fake.trouble.httpFor = {};
});

function connect(retries?: number): Promise<Hivemind> {
  return Hivemind.connect({ url: fake.url, apiKey: GOOD_KEY, retries });
}

function refuseNext(code: string, times: number): void {
  fake.trouble.refusals = { code, times };
}

function failNext(times: number, status: number, body: unknown = {}, headers: Record<string, string> = {}): void {
  fake.trouble.http = { times, status, body, headers };
}

const callsTo = (name: string) => fake.calls.filter((c) => c.name === name).length;

describe("retries after connect gave up", () => {
  const connectMs = limits.connectMs;
  afterEach(() => {
    limits.connectMs = connectMs;
  });

  it("stop sleeping, call nothing more and report nothing", async () => {
    limits.connectMs = 300;
    const heard: unknown[] = [];
    const sleeping: Promise<void>[] = [];
    timing.sleep = (_ms, abandoned) => {
      const slept = realSleep(60_000, abandoned);
      sleeping.push(slept);
      return slept;
    };
    fake.trouble.httpFor = {
      hive_whoami: { times: 99, status: 503, body: { error: "store_unavailable" }, headers: {}, delayMs: 0 },
    };
    await assert.rejects(
      Hivemind.connect({ url: fake.url, apiKey: GOOD_KEY, onCall: (call) => heard.push(call) }),
      /timed out/,
    );
    await Promise.all(sleeping);
    await new Promise((resolve) => setTimeout(resolve, 100));
    assert.equal(sleeping.length, 1, "no second wait after giving up");
    assert.deepEqual(heard, []);
  });

  it("sleep ends at once when abandoned", async () => {
    const abandoned = new AbortController();
    const started = performance.now();
    const slept = realSleep(60_000, abandoned.signal);
    abandoned.abort();
    await slept;
    assert.ok(performance.now() - started < 1_000);
  });
});

describe("retries", () => {
  it("never retries a write because of another call's failure", async () => {
    await using hive = await connect();
    const busy = { error: "store_unavailable" };
    fake.trouble.httpFor = {
      hive_write: { times: 1, status: 0, body: {}, headers: {}, delayMs: 50 },
      hive_get: { times: 3, status: 503, body: busy, headers: { "retry-after": "0" }, delayMs: 0 },
    };
    const [written, got] = await Promise.allSettled([
      hive.write("fact", "The billing service deploys on Fridays."),
      hive.get("e1"),
    ]);
    assert.equal(written.status, "rejected");
    assert.equal(got.status, "rejected");
    assert.equal(callsTo("hive_write"), 0);
  });

  it("retries a read after store_unavailable", async () => {
    await using hive = await connect();
    refuseNext("store_unavailable", 2);
    const hits = await hive.search("deploys");
    assert.equal(hits.count, 1);
    assert.equal(callsTo("hive_search"), 3);
    assert.equal(waits.length, 2);
  });

  it("does not retry a write after store_unavailable", async () => {
    await using hive = await connect();
    refuseNext("store_unavailable", 1);
    await assert.rejects(hive.write("fact", "The billing service deploys on Fridays."), { code: "store_unavailable" });
    assert.equal(callsTo("hive_write"), 1);
    assert.deepEqual(waits, []);
  });

  it("retries a write after fleet_busy", async () => {
    await using hive = await connect();
    refuseNext("fleet_busy", 1);
    const reply = JSON.parse(await hive.runTool("hive_write", { kind: "fact" }));
    assert.equal(reply.id, "e2");
    assert.equal(callsTo("hive_write"), 2);
  });

  it("returns the refusal when retries run out", async () => {
    await using hive = await connect(2);
    refuseNext("fleet_busy", 5);
    const reply = JSON.parse(await hive.runTool("hive_write", { kind: "fact" }));
    assert.equal(reply.error.code, "fleet_busy");
    assert.equal(callsTo("hive_write"), 3);
  });

  it("does not retry with retries 0", async () => {
    await using hive = await connect(0);
    refuseNext("fleet_busy", 1);
    await assert.rejects(hive.search("deploys"), HivemindError);
    assert.equal(callsTo("hive_search"), 1);
    assert.deepEqual(waits, []);
  });

  it("does not retry other refusals", async () => {
    await using hive = await connect();
    refuseNext("not_found", 1);
    await assert.rejects(hive.search("deploys"), { code: "not_found" });
    assert.equal(callsTo("hive_search"), 1);
  });

  it("refuses negative retries", async () => {
    await assert.rejects(connect(-1), RangeError);
  });

  it("retries any tool after a 503 from the key check, waiting for Retry-After", async () => {
    await using hive = await connect();
    failNext(1, 503, { error: "store_unavailable", detail: "busy" }, { "retry-after": "2" });
    const reply = JSON.parse(await hive.runTool("hive_write", { kind: "fact" }));
    assert.equal(reply.id, "e2");
    assert.ok(waits[0]! >= 1_500 && waits[0]! <= 2_500);
  });

  for (const header of ["-30", "", "soon", "Infinity", "0x10", "1_0", "1e1", "+5", "5.", ".5"]) {
    it(`backs off as usual for the Retry-After ${JSON.stringify(header)}`, async () => {
      await using hive = await connect();
      failNext(1, 503, { error: "store_unavailable" }, { "retry-after": header });
      await hive.runTool("hive_write", { kind: "fact" });
      assert.ok(waits[0]! >= 750 && waits[0]! <= 1_250);
    });
  }

  for (const header of ["5", " 5 ", "5.0"]) {
    it(`waits for the Retry-After ${JSON.stringify(header)}`, async () => {
      await using hive = await connect();
      failNext(1, 503, { error: "store_unavailable" }, { "retry-after": header });
      await hive.runTool("hive_write", { kind: "fact" });
      assert.ok(waits[0]! >= 3_750 && waits[0]! <= 6_250);
    });
  }

  it("retries a read after a gateway error", async () => {
    await using hive = await connect();
    failNext(2, 502);
    const hits = await hive.search("deploys");
    assert.equal(hits.count, 1);
    assert.equal(fake.trouble.http.times, 0);
  });

  it("does not retry a write after a gateway error", async () => {
    await using hive = await connect();
    failNext(1, 503);
    await assert.rejects(hive.write("fact", "x"), (error) => !(error instanceof HivemindError));
    assert.deepEqual(waits, []);
  });

  it("throws the HTTP error when retries run out", async () => {
    await using hive = await connect(1);
    failNext(3, 504);
    await assert.rejects(hive.search("deploys"), (error) => !(error instanceof HivemindError));
    assert.equal(fake.trouble.http.times, 1);
  });

  it("never retries a 401", async () => {
    await using hive = await connect();
    failNext(3, 401, { error: "unauthorized", detail: "a key is required" });
    await assert.rejects(hive.search("deploys"), AuthenticationError);
    assert.equal(fake.trouble.http.times, 2);
  });
});

describe("retry rules", () => {
  const cases: [string, string | undefined, HttpFailure | undefined, boolean][] = [
    ["hive_write", "fleet_busy", undefined, true],
    ["hive_write", "store_unavailable", undefined, false],
    ["hive_search", "store_unavailable", undefined, true],
    ["hive_write", undefined, { status: 503, error: "store_unavailable" }, true],
    ["hive_write", undefined, { status: 503 }, false],
    ["hive_list", undefined, { status: 503 }, true],
    ["hive_pinned", undefined, { status: 500 }, false],
    ["hive_get", "not_found", undefined, false],
    ["hive_get", undefined, undefined, false],
  ];
  for (const [tool, code, http, expected] of cases) {
    it(`${tool} ${code ?? http?.status ?? "nothing"} -> ${expected}`, () => {
      assert.equal(worthRetrying(tool, { code, http }), expected);
    });
  }

  it("waits from one second, doubling, with jitter", () => {
    const first = waitBefore(1);
    const second = waitBefore(2);
    assert.ok(first >= 750 && first <= 1_250);
    assert.ok(second >= 1_500 && second <= 2_500);
  });

  it("caps a long Retry-After at ten seconds", () => {
    assert.equal(waitBefore(1, { status: 503, retryAfter: 60 }), 10_000);
  });
});
