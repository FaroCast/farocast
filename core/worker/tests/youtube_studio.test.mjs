// Offline tests for the YouTube Studio tasks (tasks/youtube_studio.mjs): the channel guard, and that every task leaves
// Studio for about:blank when it ends, so tabs do not pile up in the Farocast group, while a live change that failed
// keeps its page. The session is a stand-in that answers page functions from a script and records leaving the page;
// no browser, no network. Run from core/worker: node --test tests/youtube_studio.test.mjs
import { test } from "node:test";
import assert from "node:assert/strict";
import { check, thumbnail, captions } from "../tasks/youtube_studio.mjs";

const CH = "UCaaaaaaaaaaaaaaaaaaaaaa";
const cfg = { browser: { navigation_timeout_ms: 1000, wait_until: "load" } };

function stubSession(answers) {
  const calls = [];
  return {
    calls,
    run: async () => {
      const a = answers.shift();
      if (a instanceof Error) throw a;
      return a;
    },
    runOnce: async (fn) => { calls.push("leave"); assert.match(fn.toString(), /about:blank/); return "about:blank"; },
  };
}

test("check leaves Studio after a read-only look", async () => {
  const s = stubSession([{ signed_in: true, channel: CH, channel_ok: true }, { video_open: true }]);
  const r = await check(s, cfg, { channel_id: CH, video_id: "vid" }, () => {});
  assert.equal(r.video_open, true);
  assert.equal(r.dry_run, true);
  assert.deepEqual(s.calls, ["leave"]);
});

test("check leaves Studio even when the page fails", async () => {
  const s = stubSession([new Error("page broke")]);
  await assert.rejects(check(s, cfg, { channel_id: CH, video_id: "vid" }, () => {}));
  assert.deepEqual(s.calls, ["leave"]);
});

test("a live change that fails stays on its page to look at", async () => {
  const s = stubSession([{ signed_in: true, channel: CH, channel_ok: true }, { ok: false, error: "phone" }]);
  const r = await thumbnail(s, cfg, { channel_id: CH, video_id: "vid", path: "/x.png", live: true }, () => {});
  assert.equal(r.ok, false);
  assert.deepEqual(s.calls, []);
});

test("a dry-run change leaves Studio", async () => {
  const s = stubSession([{ signed_in: true, channel: CH, channel_ok: true }, { ok: true, dry_run: true }]);
  await thumbnail(s, cfg, { channel_id: CH, video_id: "vid", path: "/x.png" }, () => {});
  assert.deepEqual(s.calls, ["leave"]);
});

test("another channel stops the task before any change", async () => {
  const s = stubSession([{ signed_in: true, channel: "UCbbbbbbbbbbbbbbbbbbbbbb", channel_ok: false }]);
  await assert.rejects(captions(s, cfg, { channel_id: CH, video_id: "vid", path: "/x.srt" }, () => {}), /not UCa+; switch channel/);
  assert.deepEqual(s.calls, ["leave"]);
});

test("no channel id, no task: the channel is never guessed", async () => {
  const s = stubSession([]);
  await assert.rejects(thumbnail(s, cfg, { video_id: "vid", path: "/x.png", live: true }, () => {}), /channel_id is required/);
});

test("a Chrome that is not signed in says so", async () => {
  const s = stubSession([{ signed_in: false, url: "https://accounts.google.com/" }]);
  await assert.rejects(captions(s, cfg, { channel_id: CH, video_id: "vid", path: "/x.srt" }, () => {}), /not signed in/);
});
