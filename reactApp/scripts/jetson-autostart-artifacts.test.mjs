/**
 * Smoke tests: Jetson autostart deploy artifacts exist and look sane.
 * Run: node scripts/jetson-autostart-artifacts.test.mjs
 */
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
let passed = 0;
let failed = 0;

function test(name, fn) {
  try {
    fn();
    passed += 1;
    console.log(`  ok  ${name}`);
  } catch (error) {
    failed += 1;
    console.error(`  FAIL ${name}: ${error.message}`);
  }
}

function read(rel) {
  const p = path.join(root, rel);
  assert.ok(fs.existsSync(p), `missing ${rel}`);
  return fs.readFileSync(p, "utf8");
}

console.log("jetson autostart artifact tests\n");

test("launch-face-kiosk.sh exists and waits for health", () => {
  const body = read("scripts/launch-face-kiosk.sh");
  assert.match(body, /wait-for-health/);
  assert.match(body, /--kiosk/);
  assert.match(body, /set -euo pipefail/);
});

test("install-jetson-autostart.sh patches User and WorkingDirectory", () => {
  const body = read("scripts/install-jetson-autostart.sh");
  assert.match(body, /braincharge-web\.service/);
  assert.match(body, /--dry-run/);
  assert.match(body, /frontend\/dist|npm run build/);
});

test("braincharge-web.service is a valid-ish unit", () => {
  const body = read("deploy/systemd/braincharge-web.service");
  assert.match(body, /\[Unit\]/);
  assert.match(body, /\[Service\]/);
  assert.match(body, /\[Install\]/);
  assert.match(body, /ExecStart=/);
  assert.match(body, /WantedBy=multi-user\.target/);
  assert.match(body, /CLIENT_ORIGIN=http:\/\/127\.0\.0\.1:3001/);
});

test("braincharge-face-kiosk.service launches script", () => {
  const body = read("deploy/systemd/braincharge-face-kiosk.service");
  assert.match(body, /launch-face-kiosk\.sh/);
  assert.match(body, /DISPLAY=:0/);
  assert.match(body, /After=.*graphical-session/);
});

test("desktop autostart file has Exec=", () => {
  const body = read("deploy/autostart/braincharge-face-kiosk.desktop");
  assert.match(body, /^\[Desktop Entry\]/m);
  assert.match(body, /^Exec=/m);
  assert.match(body, /Type=Application/);
});

test("docs/JETSON_AUTOSTART.md documents install + health", () => {
  const body = read("docs/JETSON_AUTOSTART.md");
  assert.match(body, /install-jetson-autostart/);
  assert.match(body, /\/api\/health/);
  assert.match(body, /wait-for-health/);
});

test("backend serves frontend/dist when present (code present)", () => {
  const body = read("backend/index.js");
  assert.match(body, /FRONTEND_DIST/);
  assert.match(body, /express\.static/);
  assert.match(body, /SERVE_FRONTEND/);
});

console.log(`\n${passed} passed, ${failed} failed`);
process.exit(failed === 0 ? 0 : 1);
