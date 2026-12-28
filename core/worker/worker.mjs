// Farocast browser worker: a small local HTTP service holding ONE browser session (one tab group) and running
// tasks one at a time. The Studio API and the agents call it; it never decides what to post, it only does it.
//   GET  /health                 -> connection state and controlled tabs
//   POST /run {task, args}       -> {ok, result | error, log, screenshot}; tasks listed in TASKS below
//   GET  /progress               -> the running task and its log lines so far (for live progress in Studio)
import http from "node:http";
import { loadConfig, cfHome } from "./config.mjs";
import { spawn, spawnSync } from "node:child_process";
import path from "node:path";
import { BrowserSession } from "./session.mjs";
import fs from "node:fs";

// Task code is reloaded when its file changes, so updating a task never needs a worker restart. A restart means a
// new browser connection, and before resume_session that meant a new tab group each time.
const TASK_FILES = { x: "./tasks/x.mjs", linkedin: "./tasks/linkedin.mjs", substack: "./tasks/substack.mjs", sync: "./tasks/sync.mjs",
  medium: "./tasks/medium.mjs", youtube_studio: "./tasks/youtube_studio.mjs" };
Object.assign(TASK_FILES, { chatgpt: "./tasks/chatgpt_image.mjs", google: "./tasks/google_images.mjs", gemini: "./tasks/gemini_image.mjs" });  // Studio > Images
TASK_FILES.forms = "./tasks/forms.mjs";  // Settings > Forms: fill a web form in a tab of its own, leave the final press to you
let loaded = { v: null, mods: null };
async function modules() {
  const v = Object.values(TASK_FILES).map((f) => fs.statSync(new URL(f, import.meta.url)).mtimeMs).join("-");
  if (loaded.v !== v) {
    const first = loaded.v === null;
    const mods = Object.fromEntries(await Promise.all(Object.entries(TASK_FILES)
      .map(async ([k, f]) => [k, await import(`${f}?v=${encodeURIComponent(v)}`)])));
    loaded = { v, mods };
    if (!first) log("task code changed; reloaded without reconnecting");
  }
  return loaded.mods;
}

const taskTable = async () => { const { x, linkedin, substack, sync, medium } = await modules(); return {
  "medium.list": sync.mediumList, "linkedin_newsletter.list": sync.newsletterList, "linkedin.list": sync.linkedinList, "x.list": sync.xList,
  "x.dry_run": x.dryRun, "x.post": x.post, "x.probe": x.probe, "x.metrics": x.metrics,
  "linkedin.dry_run": linkedin.dryRun, "linkedin.post": linkedin.post, "linkedin.metrics": linkedin.metrics,
  "x.comments": x.comments, "x.reply": x.reply, "linkedin.comments": linkedin.comments, "linkedin.reply": linkedin.reply,
  "substack.latest": substack.check, "substack.metrics": substack.metrics,
  "medium.metrics": medium.metrics, "linkedin_newsletter.metrics": linkedin.newsletterMetrics,
  // YouTube Studio in your Chrome, for a thumbnail or captions step the Data API refused (experimental.youtube_studio).
  "youtube_studio.check": async (...a) => (await modules()).youtube_studio.check(...a),
  "youtube_studio.thumbnail": async (...a) => (await modules()).youtube_studio.thumbnail(...a),
  "youtube_studio.captions": async (...a) => (await modules()).youtube_studio.captions(...a),
  // Studio > Images: an image from ChatGPT in the owner's account, and Google Images results (thumbnails, pages).
  "chatgpt.image": async (...a) => (await modules()).chatgpt.generate(...a),
  "gemini.image": async (...a) => (await modules()).gemini.generate(...a),  // experimental, off unless turned on in Settings
  "google.images": async (...a) => (await modules()).google.search(...a),
  // Settings > Forms: fill one form, or open sign-up pages, and leave the final button to you (tasks/forms.mjs).
  "forms.fill": async (...a) => (await modules()).forms.fill(...a),
  "forms.open_pages": async (...a) => (await modules()).forms.open_pages(...a),
  // Maintenance: close the controlled tab (used by the robustness test; a fresh tab opens on the next task).
  "browser.close_tab": async (session) => ({ closed: !!(await session.call("browser_tabs", { action: "close" })) }),
  // Debugging: what the controlled tab shows right now (Studio's "Show the browser" button).
  "browser.snapshot": async (session, _cfg, { path }) => session.runOnce(async (page, p) => {
    await page.screenshot({ path: p });
    const state = await page.evaluate(() => ({ visibility: document.visibilityState, focused: document.hasFocus(),
      dialogs: document.querySelectorAll('[role="dialog"]').length }));
    return { url: page.url(), title: await page.title(), path: p, ...state };
  }, [path], 20000),
}; };

let cfg = loadConfig();
let current = null; // {task, run, started, lines[]} while a task runs

// The shared activity log ($FAROCAST_HOME/logs/activity.jsonl, see core/agent/activity.py): task start and end, each
// progress line (debug) and errors, whoever called the worker (Studio, the scheduler or an agent).
const ACTIVITY = path.join(cfHome(), "logs", "activity.jsonl");
function activity(level, kind, title, detail = "") {
  const row = { at: new Date().toISOString().replace(/\.\d+Z$/, "+00:00"), level, source: "browser", kind, title };
  if (detail) row.detail = String(detail).slice(0, 500);
  try { fs.mkdirSync(path.dirname(ACTIVITY), { recursive: true }); fs.appendFileSync(ACTIVITY, JSON.stringify(row) + "\n"); }
  catch { /* the log must never stop a task */ }
}
// Anything that writes in public (a post, a reply) raises a desktop pop-up whoever started it.
const PUBLIC_WRITE = /\.(post|reply)$/;
let hasNotify = null;
function popup(title, body, urgency = "normal") {
  if ((cfg.notifications || {}).desktop !== true) return;  // one switch, off by default
  if (hasNotify === null) hasNotify = spawnSync("sh", ["-c", "command -v notify-send"]).status === 0;
  if (!hasNotify) return;
  try { spawn("notify-send", ["-a", "Farocast", "-u", urgency, title, String(body).slice(0, 300)], { stdio: "ignore", detached: true }).unref(); }
  catch { /* no desktop session */ }
}
const log = (...a) => {
  const line = a.map((x) => (typeof x === "string" ? x : JSON.stringify(x))).join(" ");
  console.log(new Date().toISOString(), line);
  if (current) {
    current.lines.push({ at: new Date().toISOString(), text: line });
    if (!/^task (start|end)/.test(line)) activity(/fail|error/i.test(line) ? "warn" : "debug", "browser.line", `${current.task}: ${line.slice(0, 200)}`);
  }
};
const session = new BrowserSession(cfg, log);
let queue = Promise.resolve();
let busy = null;

async function runTask(name, args) {
  const TASKS = await taskTable();
  const fn = TASKS[name];
  if (!fn) throw new Error(`unknown task ${name}; known: ${Object.keys(TASKS).join(", ")}`);
  const job = queue.then(async () => {
    busy = name;
    current = { task: name, run: args?._run?.id || null, started: new Date().toISOString(), lines: [] };
    log("task start", name);
    activity("info", "browser.start", `Browser: ${name} started`, args?._run?.id ? `run ${args._run.id}` : "");
    if (PUBLIC_WRITE.test(name)) popup(`Writing in public: ${name}`, (args?.text || "").slice(0, 200), "critical");
    const t0 = Date.now();
    const lines = current.lines;
    session.hold();  // the whole task counts as use: no idle stop between its steps
    try {
      cfg = loadConfig(); session.cfg = cfg.browser;
      const result = await fn(session, cfg, args || {}, log);
      activity("info", "browser.done", `Browser: ${name} finished`, `${Math.round((Date.now() - t0) / 1000)} s`);
      if (PUBLIC_WRITE.test(name)) popup(`Done: ${name}`, result?.url || "", "normal");
      return { result, log: lines };
    } catch (e) {
      e.log = lines;
      activity("error", "browser.error", `Browser: ${name} failed`, e.message.split("\n")[0]);
      if (PUBLIC_WRITE.test(name)) popup(`FAILED: ${name}`, e.message.split("\n")[0], "critical");
      if (args?._run?.screenshot) {  // what the tab showed when it failed
        try {
          await session.runOnce(async (page, p) => { await page.screenshot({ path: p }); return true; }, [args._run.screenshot], 20000);
          e.screenshot = args._run.screenshot; log("saved a screenshot of the tab");
        } catch (err) { log("could not take a screenshot:", err.message.split("\n")[0]); }
      }
      throw e;
    } finally { session.release(); busy = null; log("task end", name); current = null; }
  });
  queue = job.catch(() => {});
  return job;
}

const server = http.createServer(async (req, res) => {
  const send = (code, obj) => { res.writeHead(code, { "content-type": "application/json" }); res.end(JSON.stringify(obj)); };
  try {
    if (req.method === "GET" && req.url === "/health") return send(200, { busy, tasks: Object.keys(await taskTable()), ...(await session.status()) });
    if (req.method === "GET" && req.url === "/progress") return send(200, current || { task: null, lines: [] });
    if (req.method === "POST" && req.url === "/run") {
      let body = ""; for await (const chunk of req) body += chunk;
      const { task, args } = JSON.parse(body || "{}");
      try { const r = await runTask(task, args); return send(200, { ok: true, task, result: r.result, log: r.log }); }
      catch (e) {
        log("task error", task, e.message.split("\n")[0]);
        return send(200, { ok: false, task, error: e.message.replace(/\u001b\[[0-9;]*m/g, "").slice(0, 2000),
          log: e.log || [], screenshot: e.screenshot || null });
      }
    }
    send(404, { error: "not found" });
  } catch (e) { send(500, { error: e.message }); }
});

// A task that runs far longer than usual is probably stuck on a page (a login wall, a changed layout): say so once.
setInterval(() => {
  if (!current || current.warned) return;
  const mins = Number((cfg.notifications || {}).stuck_minutes ?? 15);
  if (mins > 0 && Date.now() - Date.parse(current.started) > mins * 60000) {
    current.warned = true;
    const last = current.lines.at(-1)?.text || "";
    activity("warn", "browser.stuck", `Browser: ${current.task} has been running ${mins}+ min`, last);
    popup(`Farocast: ${current.task} looks stuck`, `Running for over ${mins} min. Last line: ${last}`, "normal");
  }
}, 60000).unref();

server.listen(cfg.browser.worker_port, cfg.browser.worker_host, () =>
  log(`browser worker on http://${cfg.browser.worker_host}:${cfg.browser.worker_port}`));
for (const sig of ["SIGINT", "SIGTERM"]) process.on(sig, async () => { await session.drop(); process.exit(0); });
