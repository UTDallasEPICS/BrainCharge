/**
 * Unit tests for wait-for-health.mjs — regular paths + edge cases.
 * Run: node scripts/wait-for-health.test.mjs
 * Exit 0 = all pass.
 */
import assert from "node:assert/strict";
import {
  parseArgs,
  probeHealth,
  waitForHealth,
  main,
  DEFAULT_URL,
} from "./wait-for-health.mjs";

let passed = 0;
let failed = 0;

async function test(name, fn) {
  try {
    await fn();
    passed += 1;
    console.log(`  ok  ${name}`);
  } catch (error) {
    failed += 1;
    console.error(`  FAIL ${name}`);
    console.error(`       ${error.message}`);
  }
}

function mockFetchSequence(responses) {
  let i = 0;
  return async () => {
    const next = responses[Math.min(i, responses.length - 1)];
    i += 1;
    if (typeof next === "function") return next();
    if (next instanceof Error) throw next;
    return next;
  };
}

function jsonResponse(status, body) {
  return {
    ok: status >= 200 && status < 300,
    status,
    json: async () => body,
  };
}

console.log("wait-for-health tests\n");

// --- parseArgs ---
await test("parseArgs: defaults", () => {
  const prev = { ...process.env };
  delete process.env.BRAINCHARGE_HEALTH_URL;
  delete process.env.BRAINCHARGE_HEALTH_TIMEOUT_S;
  delete process.env.BRAINCHARGE_HEALTH_INTERVAL_MS;
  const o = parseArgs([]);
  assert.equal(o.url, DEFAULT_URL);
  assert.equal(o.timeoutS, 120);
  assert.equal(o.intervalMs, 1000);
  Object.assign(process.env, prev);
});

await test("parseArgs: flags override", () => {
  const o = parseArgs(["--url", "http://x/y", "--timeout", "5", "--interval-ms", "50"]);
  assert.equal(o.url, "http://x/y");
  assert.equal(o.timeoutS, 5);
  assert.equal(o.intervalMs, 50);
});

await test("parseArgs: help flag", () => {
  assert.equal(parseArgs(["--help"]).help, true);
});

// --- probeHealth: regular ---
await test("probeHealth: ready when ok:true", async () => {
  const r = await probeHealth(
    "http://127.0.0.1:3001/api/health",
    async () => jsonResponse(200, { ok: true, service: "braincharge-calendar-api" })
  );
  assert.equal(r.ready, true);
  assert.equal(r.reason, "ok");
});

await test("probeHealth: not ready when ok:false", async () => {
  const r = await probeHealth("http://127.0.0.1:3001/api/health", async () =>
    jsonResponse(200, { ok: false })
  );
  assert.equal(r.ready, false);
  assert.equal(r.reason, "ok-false");
});

await test("probeHealth: http 503", async () => {
  const r = await probeHealth("http://127.0.0.1:3001/api/health", async () =>
    jsonResponse(503, { ok: false })
  );
  assert.equal(r.ready, false);
  assert.equal(r.reason, "http-error");
  assert.equal(r.status, 503);
});

await test("probeHealth: connection refused treated as not ready", async () => {
  const err = new Error("connect");
  err.code = "ECONNREFUSED";
  const r = await probeHealth("http://127.0.0.1:3001/api/health", async () => {
    throw err;
  });
  assert.equal(r.ready, false);
  assert.equal(r.reason, "ECONNREFUSED");
});

// --- probeHealth: edge cases ---
await test("probeHealth: missing url", async () => {
  const r = await probeHealth("", async () => jsonResponse(200, { ok: true }));
  assert.equal(r.ready, false);
  assert.equal(r.reason, "missing-url");
});

await test("probeHealth: invalid url", async () => {
  const r = await probeHealth("not a url", async () => jsonResponse(200, { ok: true }));
  assert.equal(r.ready, false);
  assert.equal(r.reason, "invalid-url");
});

await test("probeHealth: unsupported protocol", async () => {
  const r = await probeHealth("ftp://127.0.0.1/health", async () =>
    jsonResponse(200, { ok: true })
  );
  assert.equal(r.ready, false);
  assert.equal(r.reason, "unsupported-protocol");
});

await test("probeHealth: non-json body", async () => {
  const r = await probeHealth("http://127.0.0.1:3001/api/health", async () => ({
    ok: true,
    status: 200,
    json: async () => {
      throw new Error("bad json");
    },
  }));
  assert.equal(r.ready, false);
  assert.equal(r.reason, "non-json");
});

await test("probeHealth: ok missing from body", async () => {
  const r = await probeHealth("http://127.0.0.1:3001/api/health", async () =>
    jsonResponse(200, { service: "x" })
  );
  assert.equal(r.ready, false);
  assert.equal(r.reason, "ok-false");
});

// --- waitForHealth: regular ---
await test("waitForHealth: succeeds on first probe", async () => {
  const r = await waitForHealth({
    url: "http://127.0.0.1:3001/api/health",
    timeoutS: 5,
    intervalMs: 10,
    fetchImpl: async () => jsonResponse(200, { ok: true }),
    sleep: async () => {},
  });
  assert.equal(r.ready, true);
  assert.equal(r.attempts, 1);
});

await test("waitForHealth: retries then succeeds (boot race)", async () => {
  const fetchImpl = mockFetchSequence([
    Object.assign(new Error("down"), { code: "ECONNREFUSED" }),
    Object.assign(new Error("down"), { code: "ECONNREFUSED" }),
    jsonResponse(200, { ok: true }),
  ]);
  const r = await waitForHealth({
    url: "http://127.0.0.1:3001/api/health",
    timeoutS: 10,
    intervalMs: 1,
    fetchImpl,
    sleep: async () => {},
  });
  assert.equal(r.ready, true);
  assert.equal(r.attempts, 3);
});

// --- waitForHealth: edge cases ---
await test("waitForHealth: timeout with advancing clock", async () => {
  let clock = 0;
  const r = await waitForHealth({
    url: "http://127.0.0.1:3001/api/health",
    timeoutS: 2,
    intervalMs: 500,
    fetchImpl: async () => {
      const err = new Error("down");
      err.code = "ECONNREFUSED";
      throw err;
    },
    sleep: async (ms) => {
      clock += ms;
    },
    now: () => clock,
  });
  assert.equal(r.ready, false);
  assert.equal(r.reason, "timeout");
  assert.ok(r.attempts >= 2);
});

await test("waitForHealth: fail fast on invalid URL", async () => {
  let fetches = 0;
  const r = await waitForHealth({
    url: "::::",
    timeoutS: 30,
    intervalMs: 100,
    fetchImpl: async () => {
      fetches += 1;
      return jsonResponse(200, { ok: true });
    },
    sleep: async () => {},
  });
  assert.equal(r.ready, false);
  assert.equal(r.reason, "invalid-url");
  assert.equal(r.attempts, 1);
  assert.equal(fetches, 0);
});

await test("waitForHealth: bad timeout rejected", async () => {
  const r = await waitForHealth({
    url: "http://127.0.0.1:3001/api/health",
    timeoutS: 0,
    intervalMs: 100,
  });
  assert.equal(r.ready, false);
  assert.equal(r.reason, "bad-timeout");
});

await test("waitForHealth: bad interval rejected", async () => {
  const r = await waitForHealth({
    url: "http://127.0.0.1:3001/api/health",
    timeoutS: 5,
    intervalMs: -1,
  });
  assert.equal(r.ready, false);
  assert.equal(r.reason, "bad-interval");
});

await test("waitForHealth: recovers after http-error then ok", async () => {
  const fetchImpl = mockFetchSequence([
    jsonResponse(502, { error: "starting" }),
    jsonResponse(200, { ok: true }),
  ]);
  const r = await waitForHealth({
    url: "http://127.0.0.1:3001/api/health",
    timeoutS: 5,
    intervalMs: 1,
    fetchImpl,
    sleep: async () => {},
  });
  assert.equal(r.ready, true);
  assert.equal(r.attempts, 2);
});

// --- main() exit codes ---
await test("main: help exits 0", async () => {
  const code = await main(["--help"]);
  assert.equal(code, 0);
});

await test("main: invalid url exits 2", async () => {
  const code = await main(["--url", "not-valid", "--timeout", "1", "--interval-ms", "10"]);
  assert.equal(code, 2);
});

console.log(`\n${passed} passed, ${failed} failed`);
process.exit(failed === 0 ? 0 : 1);
