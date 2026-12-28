// One long-lived connection to the user's Chrome through the Playwright Extension: one tab group for the whole
// run of the worker. Reconnects when the connection drops (extension reloaded, Chrome restarted, group closed);
// a closed tab needs nothing, the MCP server opens a fresh one on the next action.
// The Playwright MCP child (about 380 MB) starts on the first task and stops after browser.idle_stop_minutes with
// no task; the next task starts it again with the same token, session name and resume_session, so it rejoins the
// same tab group. With no extension token it is never stopped, because a new connection would open the
// extension's connect tab.
import { Client } from "@modelcontextprotocol/sdk/client/index.js";
import { StdioClientTransport } from "@modelcontextprotocol/sdk/client/stdio.js";
import { patchRelay } from "./patch-relay.mjs";
import { repoPath } from "./config.mjs";

// A page error comes back inside the tool result and only needs a retry; a transport error (thrown by the MCP
// client: connection closed, request timed out, extension gone) needs a fresh connection.
class PageError extends Error {}
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

export class BrowserSession {
  constructor(cfg, log = console.log) {
    this.cfg = cfg.browser; this.log = log; this.client = null; this.connecting = null; this.lastError = null;
    this.active = 0; this.idleTimer = null; this.lastUse = 0; this.idleStops = 0; this.stoppedIdleAt = null;
  }

  // Minutes without a task before the MCP child is stopped; 0 (or no extension token) keeps it running.
  idleMs() {
    const mins = Number(this.cfg.idle_stop_minutes ?? 10);
    if (!(mins > 0) || !this.cfg.extension_token) return 0;
    return mins * 60000;
  }

  // Something is using the connection (a task, or one call): no idle stop until it is done.
  hold() { this.active++; clearTimeout(this.idleTimer); this.idleTimer = null; }
  release() { this.active = Math.max(0, this.active - 1); this.lastUse = Date.now(); this.armIdle(); }

  // Run fn with the connection held (the worker wraps each task, so pauses between a task's steps never count).
  async during(fn) { this.hold(); try { return await fn(); } finally { this.release(); } }

  armIdle() {
    clearTimeout(this.idleTimer); this.idleTimer = null;
    const ms = this.idleMs();
    if (!ms || this.active || !this.client) return;
    this.idleTimer = setTimeout(() => this.idleStop(), ms);
    this.idleTimer.unref?.();
  }

  async idleStop() {
    this.idleTimer = null;
    if (this.active || this.connecting || !this.client) return;
    const mins = Math.round(this.idleMs() / 600) / 100;
    this.log(`no task for ${mins} min: stopping the browser connection to free memory; the next task starts it again`);
    this.idleStops++; this.stoppedIdleAt = new Date().toISOString();
    await this.drop();
  }

  async connect() {
    if (this.client) return this.client;
    if (this.connecting) return this.connecting;
    this.connecting = (async () => {
      const env = { ...process.env };
      if (this.cfg.extension_token) env.PLAYWRIGHT_MCP_EXTENSION_TOKEN = this.cfg.extension_token;
      // background: the agent's tab never takes focus or switches your tabs. resume_session: reuse the one
      // Farocast tab group (wherever you put it) instead of opening a new group on each connection.
      env.PLAYWRIGHT_MCP_BACKGROUND = String(this.cfg.background !== false);
      env.PLAYWRIGHT_MCP_RESUME_SESSION = String(this.cfg.resume_session !== false);
      patchRelay(this.log);
      const transport = new StdioClientTransport({
        command: repoPath(this.cfg.mcp_command), args: ["--extension", "--session-name", this.cfg.session_name], env,
      });
      const client = new Client({ name: "farocast-browser-worker", version: "1" });
      await client.connect(transport);
      transport.onclose = () => { this.log("browser connection closed"); this.client = null; };
      this.client = client; this.stoppedIdleAt = null;
      this.log("browser connected, tab group:", this.cfg.session_name);
      this.armIdle();
      return client;
    })();
    try { return await this.connecting; } finally { this.connecting = null; }
  }

  async drop() {
    clearTimeout(this.idleTimer); this.idleTimer = null;
    const c = this.client; this.client = null;
    try { await c?.close(); } catch { /* already gone */ }
  }

  // { use: false } (the health check) neither connects nor counts as use, so polling never keeps the child alive.
  async call(name, args, timeoutMs, { use = true } = {}) {
    if (!use && !this.client) throw new Error("not connected");
    if (use) this.hold();
    try { return await this.callHeld(name, args, timeoutMs, use); } finally { if (use) this.release(); }
  }

  async callHeld(name, args, timeoutMs, use) {
    const client = use ? await this.connect() : this.client;
    let r;
    try {
      r = await client.callTool({ name, arguments: args }, undefined, { timeout: timeoutMs || 120000 });
    } catch (e) {
      // A timed-out or broken call leaves the connection hung (it still reads as connected, and every later call
      // times out). Drop it so the next call, from any task or the health check, connects afresh.
      this.log(`connection dropped after: ${String(e.message || e).split("\n")[0].slice(0, 160)}`);
      await this.drop();
      throw e;
    }
    const text = (r.content || []).map((c) => c.text || "").join("\n");
    if (r.isError || /^### Error/m.test(text)) throw new PageError(text.replace(/^### Error\s*/m, "").slice(0, 1500));
    return text;
  }

  // Run a page function (serialised, so it may use only its arguments) in the controlled tab.
  async runOnce(fn, args, timeoutMs) {
    // Chrome pauses rendering in a tab that is not in front, and Playwright's visible/stable checks then wait
    // until they time out. Bring the controlled tab to the front of its own window first (browser.bring_to_front).
    const front = this.cfg.bring_to_front ? "await page.bringToFront().catch(() => {}); " : "";
    const code = `async (page) => { ${front}return await (${fn.toString()})(page, ...${JSON.stringify(args)}); }`;
    const text = await this.call("browser_run_code_unsafe", { code }, timeoutMs);
    const m = text.match(/### Result\n([\s\S]*?)(\n### |$)/);
    return m ? JSON.parse(m[1].trim()) : null;
  }

  // Retries with backoff; a connection-type error triggers a reconnect first. `idempotent=false` (a click that
  // publishes) is never retried after it may have taken effect: the caller decides from the page what happened.
  async run(fn, args = [], { retries = this.cfg.retries, idempotent = true, timeoutMs } = {}) {
    let last;
    for (let attempt = 0; attempt <= (idempotent ? retries : 0); attempt++) {
      try { return await this.runOnce(fn, args, timeoutMs); } catch (e) {
        last = e; this.lastError = e.message.slice(0, 300);
        const kind = e instanceof PageError ? "page" : "connection";
        // A page prompt ("Leave site?" when a half-typed draft is left behind) blocks every further step.
        // Leaving is always safe here: nothing has been posted, the draft is thrown away.
        if (/modal state/i.test(e.message)) {
          await this.call("browser_handle_dialog", { accept: true }).catch(() => {});
          this.log("answered a page prompt (leave page) so the next try can start clean");
        }
        this.log(`attempt ${attempt + 1} failed (${kind}): ${e.message.split("\n").filter(Boolean)[0]?.slice(0, 200)}`);
        await sleep(this.cfg.retry_backoff_ms * (attempt + 1));
      }
    }
    throw last;
  }

  idleInfo() {
    const ms = this.idleMs();
    return { idle_stop_minutes: ms / 60000, idle_stops: this.idleStops, stopped_idle_at: this.stoppedIdleAt,
      idle_stop_due: this.idleTimer && this.lastUse ? new Date(this.lastUse + ms).toISOString() : null };
  }

  async status() {
    try {
      return { connected: !!this.client, ...this.idleInfo(),
        tabs: this.client ? await this.call("browser_tabs", { action: "list" }, 30000, { use: false }) : null };
    } catch (e) { return { connected: false, ...this.idleInfo(), error: e.message.slice(0, 200) }; }
  }
}
