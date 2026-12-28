// Offline tests for the idle stop of the Playwright MCP child (session.mjs, browser.idle_stop_minutes).
// The child is tests/fake_mcp.mjs, an MCP server with no browser, so nothing here reaches Chrome or the extension.
// Run from core/worker: node --test tests/idle_stop.test.mjs
import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { BrowserSession } from "../session.mjs";

const FAKE = path.join(path.dirname(fileURLToPath(import.meta.url)), "fake_mcp.mjs");
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const alive = (pid) => { try { process.kill(pid, 0); return true; } catch { return false; } };

function setup(extra = {}) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "fc-idle-"));
  process.env.FAKE_MCP_LOG = path.join(dir, "starts.jsonl");
  const cfg = { browser: { mcp_command: FAKE, session_name: "Farocast", extension_token: "test-token-0123456789",
    background: true, resume_session: true, retries: 0, retry_backoff_ms: 1, idle_stop_minutes: 0.005, ...extra } };  // 300 ms
  const lines = [];
  const s = new BrowserSession(cfg, (...a) => lines.push(a.join(" ")));
  const starts = () => (fs.existsSync(process.env.FAKE_MCP_LOG)
    ? fs.readFileSync(process.env.FAKE_MCP_LOG, "utf8").trim().split("\n").filter(Boolean).map((l) => JSON.parse(l)) : []);
  return { s, starts, lines };
}

test("nothing starts until the first task", async () => {
  const { s, starts } = setup();
  const st = await s.status();
  assert.equal(st.connected, false);
  assert.equal(starts().length, 0);
});

test("the child stops after the idle time and starts again, with the same token and tab group", async () => {
  const { s, starts, lines } = setup();
  try {
    const first = await s.run(() => 1);
    assert.ok(alive(first.pid));
    await sleep(700);
    assert.equal(s.client, null, "connection dropped after the idle time");
    assert.ok(!alive(first.pid), "child process gone");
    assert.ok(lines.some((l) => /no task for .* min: stopping the browser connection/.test(l)));
    assert.equal((await s.status()).connected, false);
    const second = await s.run(() => 2);
    assert.notEqual(second.pid, first.pid, "a new child for the next task");
    const all = starts();
    assert.equal(all.length, 2);
    for (const st of all) {
      assert.deepEqual(st.argv, ["--extension", "--session-name", "Farocast"]);
      assert.equal(st.env.PLAYWRIGHT_MCP_EXTENSION_TOKEN, "test-token-0123456789");
      assert.equal(st.env.PLAYWRIGHT_MCP_RESUME_SESSION, "true");
      assert.equal(st.env.PLAYWRIGHT_MCP_BACKGROUND, "true");
    }
  } finally { await s.drop(); }
});

test("a long step, or a task held between steps, is never stopped", async () => {
  const { s, starts } = setup();
  try {
    const r = await s.runOnce(() => "wait:800", []);  // one call of 800 ms, longer than the idle time
    assert.ok(alive(r.pid));
    s.hold();  // as worker.mjs does for a whole task
    await sleep(700);
    assert.ok(s.client, "held: still connected");
    await s.run(() => 3);
    assert.equal(starts().length, 1);
    s.release();
    await sleep(700);
    assert.equal(s.client, null, "released: stopped after the idle time");
  } finally { await s.drop(); }
});

test("health checks do not keep the child alive", async () => {
  const { s } = setup();
  try {
    await s.run(() => 1);
    for (let i = 0; i < 5; i++) { const st = await s.status(); assert.ok(st.tabs === null || /Farocast/.test(st.tabs)); await sleep(120); }
    assert.equal(s.client, null, "polled status did not count as use");
    assert.ok(s.idleStops >= 1);
  } finally { await s.drop(); }
});

test("no idle stop without an extension token, or with 0 minutes", async () => {
  for (const extra of [{ extension_token: "" }, { idle_stop_minutes: 0 }]) {
    const { s } = setup(extra);
    try {
      await s.run(() => 1);
      await sleep(500);
      assert.ok(s.client, `still connected with ${JSON.stringify(extra)}`);
      assert.equal(s.idleMs(), 0);
    } finally { await s.drop(); }
  }
});
