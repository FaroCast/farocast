// One long-lived connection to the user's Chrome through the Playwright Extension: one tab group for the whole
// run of the worker. Reconnects when the connection drops (extension reloaded, Chrome restarted, group closed);
// a closed tab needs nothing, the MCP server opens a fresh one on the next action.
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
      this.client = client;
      this.log("browser connected, tab group:", this.cfg.session_name);
      return client;
    })();
    try { return await this.connecting; } finally { this.connecting = null; }
  }

  async drop() {
    const c = this.client; this.client = null;
    try { await c?.close(); } catch { /* already gone */ }
  }

  async call(name, args, timeoutMs) {
    const client = await this.connect();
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

  async status() {
    try { return { connected: !!this.client, tabs: this.client ? await this.call("browser_tabs", { action: "list" }) : null }; }
    catch (e) { return { connected: false, error: e.message.slice(0, 200) }; }
  }
}
