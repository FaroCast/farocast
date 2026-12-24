// Offline tests for the Studio > Images browser tasks (tasks/chatgpt_image.mjs, gemini_image.mjs, google_images.mjs).
// A headless Chromium loads stand-in pages served from memory (no network, no real ChatGPT or Google); the session
// below runs each page function the way the worker does, from its source text, so a function that leans on outer
// variables fails here too. Run from core/worker: node --test tests/images_tasks.test.mjs
import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { chromium } from "playwright";
import { loadConfig } from "../config.mjs";
import { generate } from "../tasks/chatgpt_image.mjs";
import { search } from "../tasks/google_images.mjs";
import { generate as geminiGenerate } from "../tasks/gemini_image.mjs";

const fakeSession = (page) => {
  const exec = async (fn, args) => new Function(`return (${fn.toString()})`)()(page, ...args);
  return { run: (fn, args = []) => exec(fn, args), runOnce: (fn, args = []) => exec(fn, args) };
};

async function withPage(routes, body) {
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage();
    await page.route("**/*", (route) => {
      const u = new URL(route.request().url());
      const hit = Object.entries(routes).find(([k]) => (u.origin + u.pathname).startsWith(k));
      return hit ? route.fulfill(hit[1]) : route.fulfill({ status: 404, body: "not here" });
    });
    return await body(page);
  } finally { await browser.close(); }
}

async function pngBytes(page, w, h) {
  await page.setContent("<canvas></canvas>");
  const b64 = await page.evaluate(([w, h]) => {
    const c = document.querySelector("canvas"); c.width = w; c.height = h;
    const g = c.getContext("2d"); g.fillStyle = "#0e7470"; g.fillRect(0, 0, w, h);
    return c.toDataURL("image/png").split(",")[1];
  }, [w, h]);
  return Buffer.from(b64, "base64");
}

const CHATGPT = `<!doctype html><html><body>
<main><div id="prompt-textarea" contenteditable="true"></div>
<button data-testid="send-button" onclick="go()">Send</button></main>
<script>
function go() {
  window.__sent = document.getElementById("prompt-textarea").innerText;
  const stop = document.createElement("button"); stop.setAttribute("data-testid", "stop-button"); document.body.appendChild(stop);
  setTimeout(() => {
    const turn = document.createElement("div"); turn.setAttribute("data-message-author-role", "assistant");
    const small = new Image(); small.alt = "Generated image"; small.src = "/backend-api/estuary/content?id=thumb";
    const img = new Image(); img.alt = "Generated image"; img.src = "/backend-api/estuary/content?id=file_1";
    turn.append(small, img); document.body.appendChild(turn); stop.remove();
  }, 400);
}
</script></body></html>`;

test("chatgpt.image types the prompt, waits for the finished picture and saves it", async () => {
  const cfg = loadConfig();
  cfg.images.providers.chrome = { ...cfg.images.providers.chrome, poll_ms: 200, stable_polls: 2, wait_seconds: 15, min_px: 100 };
  const out = fs.mkdtempSync(path.join(os.tmpdir(), "cf-chatgpt-"));
  await withPage({}, async (page) => {
    const big = await pngBytes(page, 320, 200);
    const small = await pngBytes(page, 120, 80);
    await page.route("**/*", (route) => {
      const u = new URL(route.request().url());
      if (u.pathname === "/") return route.fulfill({ contentType: "text/html", body: CHATGPT });
      if (u.pathname === "/backend-api/estuary/content") return route.fulfill({ contentType: "image/png", body: u.searchParams.get("id") === "file_1" ? big : small });
      return route.fulfill({ status: 404, body: "" });
    });
    const logs = [];
    const r = await generate(fakeSession(page), cfg, { prompt: "A lighthouse\nat dusk", out_dir: out }, (...a) => logs.push(a.join(" ")));
    assert.equal(await page.evaluate(() => window.__sent), "A lighthouse at dusk");
    assert.equal(r.files.length, 1);
    assert.equal(r.files[0].how, "fetched");
    assert.equal(r.files[0].width, 320, "the largest picture, not the preview");
    assert.deepEqual(fs.readFileSync(r.files[0].path), big);
    assert.match(r.chat_url, /^https:\/\/chatgpt\.com\//);
  });
});

test("chatgpt.image reports a text-only answer instead of waiting forever", async () => {
  const cfg = loadConfig();
  cfg.images.providers.chrome = { ...cfg.images.providers.chrome, poll_ms: 100, stable_polls: 2, wait_seconds: 10 };
  const out = fs.mkdtempSync(path.join(os.tmpdir(), "cf-chatgpt-"));
  const page = CHATGPT.replace(/setTimeout\([\s\S]*?\}, 400\);/, `const t = document.createElement("div"); t.setAttribute("data-message-author-role", "assistant"); t.innerText = "I can't create that image."; document.body.appendChild(t); stop.remove();`);
  await withPage({ "https://chatgpt.com/": { contentType: "text/html", body: page } }, async (p) => {
    await assert.rejects(generate(fakeSession(p), cfg, { prompt: "x", out_dir: out }, () => {}), /answered without an image: I can't create/);
  });
});

test("chatgpt.image says to log in when the prompt box never appears", async () => {
  const cfg = loadConfig();
  cfg.browser.navigation_timeout_ms = 1500;
  const out = fs.mkdtempSync(path.join(os.tmpdir(), "cf-chatgpt-"));
  await withPage({ "https://chatgpt.com/": { contentType: "text/html", body: "<p>Log in</p>" } }, async (p) => {
    await assert.rejects(generate(fakeSession(p), cfg, { prompt: "x", out_dir: out }, () => {}), /Log in to ChatGPT/);
  });
});

test("google.images reads results, titles, sites and original images from the page data", async () => {
  // Stand-in for the layout seen on 2026-12-09: each result is a [data-lpage] container with a data-docid, its text is
  // an optional badge, the title and the site; the page data holds ["thumbnail", h, w] then ["original", h, w].
  const cfg = loadConfig();
  cfg.images.search.sources.google = { ...cfg.images.search.sources.google, pause_ms: 50, scrolls: 1 };
  await withPage({}, async (page) => {
    const thumb = (await pngBytes(page, 120, 90)).toString("base64");
    const tile = (id, lpage, lines) => `<div data-lpage="${lpage}" data-docid="${id}"><div><img alt="" src="data:image/png;base64,${thumb}"></div>${lines.map((l) => `<div>${l}</div>`).join("")}</div>`;
    const html = `<!doctype html><body>
      ${tile("DOCA1", "https://example.org/foxes", ["Seen", "Red fox in snow, a field guide", "Example Org"])}
      ${tile("DOCB2", "https://news.example.com/fox", ["Fox two returns", "News Example"])}
      ${tile("DOCC3", "https://nodata.example.net/p", ["No original here", "Nodata"])}
      <img alt="icon" src="data:image/gif;base64,R0lGODlhAQABAAAAACw=">
      <script>var d = [["DOCA1",["https://encrypted-tbn0.gstatic.com/images?q\\u003dtbn:a",90,120],["https://cdn.example.org/fox\\u003d1.jpg",1200,1600]],
        ["DOCB2",["https://encrypted-tbn0.gstatic.com/images?q\\u003dtbn:b",90,120],["https://img.example.com/two.png",800,600]]];</script></body>`;
    await page.route("**/*", (route) => route.fulfill({ contentType: "text/html", body: html }));
    const r = await search(fakeSession(page), cfg, { url: "https://www.google.com/search?udm=2&q=red+fox", limit: 10 }, () => {});
    const byPage = Object.fromEntries(r.items.map((i) => [i.page_url, i]));
    assert.equal(r.items.length, 3);
    assert.equal(byPage["https://example.org/foxes"].title, "Red fox in snow, a field guide");
    assert.equal(byPage["https://example.org/foxes"].site, "Example Org");
    assert.equal(byPage["https://example.org/foxes"].image_url, "https://cdn.example.org/fox=1.jpg");
    assert.equal(byPage["https://example.org/foxes"].width, 1600);
    assert.equal(byPage["https://news.example.com/fox"].image_url, "https://img.example.com/two.png");
    assert.equal(byPage["https://nodata.example.net/p"].image_url, null);
    assert.ok(byPage["https://example.org/foxes"].thumb_url.startsWith("data:image/png"));
    assert.ok(!r.items.some((i) => "docid" in i));
  });
});

test("google.images refuses an address that is not a Google search", async () => {
  await assert.rejects(search(fakeSession(null), loadConfig(), { url: "https://evil.example/search?q=x" }, () => {}), /not a Google search/);
});

// Stand-in for Gemini's page: a contenteditable prompt box, a send button, a model-response turn with the picture.
const GEMINI = `<!doctype html><html><body>
<rich-textarea><div class="ql-editor" contenteditable="true" role="textbox"></div></rich-textarea>
<button aria-label="Send message" onclick="go()">Send</button>
<script>
function go() {
  window.__sent = document.querySelector(".ql-editor").innerText;
  const stop = document.createElement("button"); stop.setAttribute("aria-label", "Stop response"); document.body.appendChild(stop);
  setTimeout(() => {
    const turn = document.createElement("model-response");
    const img = new Image(); img.className = "image"; img.alt = "AI generated"; img.src = "/gen/img1.png";
    turn.append(img); document.body.appendChild(turn); stop.remove();
  }, 300);
}
</script></body></html>`;

test("gemini.image uses the same safe steps with Gemini's own selectors", async () => {
  const cfg = loadConfig();
  cfg.images.providers.gemini_chrome = { ...cfg.images.providers.gemini_chrome, poll_ms: 200, stable_polls: 2, wait_seconds: 15, min_px: 100 };
  const out = fs.mkdtempSync(path.join(os.tmpdir(), "cf-gemini-"));
  await withPage({}, async (page) => {
    const big = await pngBytes(page, 300, 300);
    await page.route("**/*", (route) => {
      const u = new URL(route.request().url());
      if (u.pathname === "/app") return route.fulfill({ contentType: "text/html", body: GEMINI });
      if (u.pathname === "/gen/img1.png") return route.fulfill({ contentType: "image/png", body: big });
      return route.fulfill({ status: 404, body: "" });
    });
    const r = await geminiGenerate(fakeSession(page), cfg, { prompt: "A harbour at dawn", out_dir: out }, () => {});
    assert.equal(await page.evaluate(() => window.__sent), "A harbour at dawn");
    assert.equal(r.files.length, 1);
    assert.match(path.basename(r.files[0].path), /^gemini-/);
    assert.deepEqual(fs.readFileSync(r.files[0].path), big);
  });
});

test("gemini.image says to log in and types nothing else when the prompt box is missing", async () => {
  const cfg = loadConfig();
  cfg.browser.navigation_timeout_ms = 1500;
  const out = fs.mkdtempSync(path.join(os.tmpdir(), "cf-gemini-"));
  await withPage({ "https://gemini.google.com/app": { contentType: "text/html", body: "<p>Sign in</p><input type=password>" } }, async (p) => {
    await assert.rejects(geminiGenerate(fakeSession(p), cfg, { prompt: "x", out_dir: out }, () => {}), /Log in to Gemini/);
    assert.equal(await p.evaluate(() => document.querySelector("input").value), "");
  });
});
