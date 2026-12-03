#!/usr/bin/env node
/**
 * Wait until the BrainCharge backend health endpoint is ready.
 *
 * Used by Jetson kiosk autostart so Chromium does not open before the API
 * (and optional served SPA) is listening. Safe to run from systemd ExecStartPre
 * or from launch-face-kiosk.sh.
 *
 * Exit codes:
 *   0 — health returned ok:true
 *   1 — timed out / fatal error
 *   2 — bad usage
 *
 * Examples:
 *   node wait-for-health.mjs
 *   node wait-for-health.mjs --url http://127.0.0.1:3001/api/health --timeout 90
 */
import path from "node:path";
import { fileURLToPath } from "node:url";
import { setTimeout as delay } from "node:timers/promises";

const DEFAULT_URL = "http://127.0.0.1:3001/api/health";
const DEFAULT_TIMEOUT_S = 120;
const DEFAULT_INTERVAL_MS = 1000;

/**
 * Parse CLI args. Unknown flags are ignored so wrappers can forward env-style options.
 * @param {string[]} argv
 */
export function parseArgs(argv) {
  const options = {
    url: process.env.BRAINCHARGE_HEALTH_URL || DEFAULT_URL,
    timeoutS: Number(process.env.BRAINCHARGE_HEALTH_TIMEOUT_S || DEFAULT_TIMEOUT_S),
    intervalMs: Number(process.env.BRAINCHARGE_HEALTH_INTERVAL_MS || DEFAULT_INTERVAL_MS),
  };

  for (let i = 0; i < argv.length; i += 1) {
    const arg = argv[i];
    if (arg === "--url" && argv[i + 1]) {
      options.url = argv[++i];
    } else if (arg === "--timeout" && argv[i + 1]) {
      options.timeoutS = Number(argv[++i]);
    } else if (arg === "--interval-ms" && argv[i + 1]) {
      options.intervalMs = Number(argv[++i]);
    } else if (arg === "--help" || arg === "-h") {
      options.help = true;
    }
  }

  return options;
}

/**
 * One health probe. Treats network failures as "not ready", not thrown errors.
 * @param {string} url
 * @param {typeof fetch} [fetchImpl]
 * @returns {Promise<{ ready: boolean, reason: string, status?: number }>}
 */
export async function probeHealth(url, fetchImpl = fetch) {
  if (!url || typeof url !== "string") {
    return { ready: false, reason: "missing-url" };
  }

  let parsed;
  try {
    parsed = new URL(url);
  } catch {
    return { ready: false, reason: "invalid-url" };
  }

  if (parsed.protocol !== "http:" && parsed.protocol !== "https:") {
    return { ready: false, reason: "unsupported-protocol" };
  }

  try {
    const response = await fetchImpl(url, {
      method: "GET",
      headers: { Accept: "application/json" },
      // AbortSignal.timeout is Node 18+; Jetson Node 18+/20 is expected.
      signal: AbortSignal.timeout(3000),
    });

    if (!response.ok) {
      return { ready: false, reason: "http-error", status: response.status };
    }

    let body;
    try {
      body = await response.json();
    } catch {
      return { ready: false, reason: "non-json", status: response.status };
    }

    // Backend returns { ok: true, service: "braincharge-calendar-api" }.
    if (body && body.ok === true) {
      return { ready: true, reason: "ok", status: response.status };
    }

    return { ready: false, reason: "ok-false", status: response.status };
  } catch (error) {
    const code = error?.cause?.code || error?.code || error?.name || "fetch-failed";
    return { ready: false, reason: String(code) };
  }
}

/**
 * Poll until ready or timeout.
 * @param {{ url: string, timeoutS: number, intervalMs: number, fetchImpl?: typeof fetch, sleep?: (ms: number) => Promise<void>, now?: () => number }} options
 */
export async function waitForHealth(options) {
  const {
    url,
    timeoutS,
    intervalMs,
    fetchImpl = fetch,
    sleep = delay,
    now = () => Date.now(),
  } = options;

  if (!Number.isFinite(timeoutS) || timeoutS <= 0) {
    return { ready: false, reason: "bad-timeout", attempts: 0 };
  }
  if (!Number.isFinite(intervalMs) || intervalMs <= 0) {
    return { ready: false, reason: "bad-interval", attempts: 0 };
  }

  const deadline = now() + timeoutS * 1000;
  let attempts = 0;
  let last = { ready: false, reason: "not-started" };

  while (now() < deadline) {
    attempts += 1;
    last = await probeHealth(url, fetchImpl);
    if (last.ready) {
      return { ready: true, reason: last.reason, attempts, status: last.status };
    }
    // Edge case: invalid URL will never succeed — fail fast.
    if (
      last.reason === "invalid-url" ||
      last.reason === "unsupported-protocol" ||
      last.reason === "missing-url"
    ) {
      return { ready: false, reason: last.reason, attempts };
    }
    const remaining = deadline - now();
    if (remaining <= 0) break;
    await sleep(Math.min(intervalMs, remaining));
  }

  return { ready: false, reason: "timeout", attempts, lastReason: last.reason };
}

function printHelp() {
  console.log(`Usage: node wait-for-health.mjs [--url URL] [--timeout SEC] [--interval-ms MS]

Waits until GET health returns JSON { "ok": true }.

Defaults:
  --url          ${DEFAULT_URL}
  --timeout      ${DEFAULT_TIMEOUT_S}
  --interval-ms  ${DEFAULT_INTERVAL_MS}
`);
}

export async function main(argv = process.argv.slice(2)) {
  const options = parseArgs(argv);
  if (options.help) {
    printHelp();
    return 0;
  }

  console.log(`[wait-for-health] Waiting for ${options.url} (timeout ${options.timeoutS}s)`);
  const result = await waitForHealth(options);

  if (result.ready) {
    console.log(`[wait-for-health] Ready after ${result.attempts} attempt(s)`);
    return 0;
  }

  console.error(
    `[wait-for-health] Failed: ${result.reason}` +
      (result.lastReason ? ` (last=${result.lastReason})` : "") +
      ` after ${result.attempts} attempt(s)`
  );
  return result.reason === "invalid-url" ||
    result.reason === "unsupported-protocol" ||
    result.reason === "bad-timeout" ||
    result.reason === "bad-interval"
    ? 2
    : 1;
}

export { DEFAULT_URL };

// Run CLI only when this file is executed directly (not when imported by tests).
const isDirectRun =
  process.argv[1] &&
  path.resolve(process.argv[1]) === fileURLToPath(import.meta.url);

if (isDirectRun) {
  main().then((code) => process.exit(code));
}
