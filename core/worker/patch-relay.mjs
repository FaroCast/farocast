// Re-applied after every install (package.json "postinstall") and before the worker connects.
//
// Why: the Playwright Chrome extension can reuse an existing tab group ("resumeSession": it adopts the one grey,
// unclaimed group with the session's title) instead of opening a new group on every connection. @playwright/mcp
// 0.0.86 does not pass that flag to the extension's connect page, so each reconnect left one more group behind.
// This adds one line to the relay: when PLAYWRIGHT_MCP_RESUME_SESSION=true, the connect page gets resumeSession=true.
// Idempotent; if the relay code changes shape, it says so and changes nothing.
import fs from "node:fs";
import path from "node:path";
import { createRequire } from "node:module";

const MARK = "PLAYWRIGHT_MCP_RESUME_SESSION";
export function patchRelay(log = console.log) {
  const require = createRequire(import.meta.url);
  let file;
  try { file = path.join(path.dirname(require.resolve("playwright-core/package.json")), "lib", "coreBundle.js"); }
  catch { log("patch-relay: playwright-core not installed"); return false; }
  const src = fs.readFileSync(file, "utf8");
  if (src.includes(MARK)) return true;
  const rx = /(\b(\w+)\.searchParams\.set\("background", "true"\);)/;
  const m = src.match(rx);
  if (!m) { log("patch-relay: relay code changed shape; tab groups will not be reused (check for a newer @playwright/mcp)"); return false; }
  const add = `${m[1]} if (process.env.${MARK} === "true") ${m[2]}.searchParams.set("resumeSession", "true");`;
  fs.writeFileSync(file + ".tmp", src.replace(rx, add));
  fs.renameSync(file + ".tmp", file);
  log("patch-relay: the extension will reuse the Farocast tab group");
  return true;
}

if (import.meta.url === `file://${process.argv[1]}`) process.exit(patchRelay() ? 0 : 1);
