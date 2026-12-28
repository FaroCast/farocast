#!/usr/bin/env node
// A stand-in for playwright-mcp in tests/idle_stop.test.mjs: an MCP server on stdio with the two tools the session
// uses. It writes one JSON line per start to $FAKE_MCP_LOG (its pid, arguments and the PLAYWRIGHT_MCP_* settings it
// was given), so a test can check how often the child started and with what. No browser, no Chrome.
import fs from "node:fs";
import { Server } from "@modelcontextprotocol/sdk/server/index.js";
import { StdioServerTransport } from "@modelcontextprotocol/sdk/server/stdio.js";
import { CallToolRequestSchema, ListToolsRequestSchema } from "@modelcontextprotocol/sdk/types.js";

const env = Object.fromEntries(Object.entries(process.env).filter(([k]) => k.startsWith("PLAYWRIGHT_MCP_")));
if (process.env.FAKE_MCP_LOG) fs.appendFileSync(process.env.FAKE_MCP_LOG, JSON.stringify({ pid: process.pid, argv: process.argv.slice(2), env }) + "\n");

const server = new Server({ name: "fake-playwright-mcp", version: "1" }, { capabilities: { tools: {} } });
server.setRequestHandler(ListToolsRequestSchema, async () => ({ tools: [
  { name: "browser_tabs", inputSchema: { type: "object" } },
  { name: "browser_run_code_unsafe", inputSchema: { type: "object" } },
] }));
server.setRequestHandler(CallToolRequestSchema, async (req) => {
  const { name, arguments: args } = req.params;
  if (name === "browser_tabs") return { content: [{ type: "text", text: "- 0: (current) [Farocast] about:blank" }] };
  // The code is not run; a "wait:<ms>" marker in it makes the call take that long (an in-flight step).
  const m = /wait:(\d+)/.exec(args?.code || "");
  if (m) await new Promise((r) => setTimeout(r, Number(m[1])));
  return { content: [{ type: "text", text: `### Result\n${JSON.stringify({ pid: process.pid })}\n` }] };
});
await server.connect(new StdioServerTransport());
