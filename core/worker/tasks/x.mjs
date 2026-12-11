// X: single post. dry-run types, verifies and clears; post needs approved=true and then clicks Post once.
import { norm, typeVerified, warnIfHidden } from "./common.mjs";

// --- page functions (run inside the browser tab; may use only their arguments) ---
// `box` and `button` are full selectors built from settings (platforms.x.composers). The compose window sits
// over the home timeline, which has its own post box with the same test ids, so every selector is scoped.
// Chrome pauses drawing in a tab that is not in front; focus and click fall back to direct DOM calls there.
async function fillComposer(page, { url, box: sel, text, timeout, waitUntil, actionTimeout }) {
  await page.goto(url, { timeout, waitUntil });  // always a fresh box: one left over can hold old text
  const box = page.locator(sel).first();
  await box.waitFor({ state: "attached", timeout });
  try { await box.click({ timeout: actionTimeout }); } catch { await box.evaluate((el) => el.focus()); }
  // A <textarea> (X since Dec 2026) takes the whole text at once through its value setter plus an input event,
  // which is what React listens to; typing line by line lost everything after the first Enter.
  if (await box.evaluate((el) => el.tagName === "TEXTAREA")) {
    await box.evaluate((el, t) => {
      Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value").set.call(el, t);
      el.dispatchEvent(new Event("input", { bubbles: true }));
    }, text);
    await page.waitForTimeout(600);
    return await box.evaluate((el) => el.value);
  }
  await page.keyboard.press("Control+A");
  await page.keyboard.press("Delete");
  const lines = text.split("\n");
  for (let i = 0; i < lines.length; i++) {
    if (lines[i]) await page.keyboard.insertText(lines[i]);
    if (i < lines.length - 1) await page.keyboard.press("Enter");
  }
  await page.waitForTimeout(600);
  return await box.evaluate((el) => (el.value !== undefined ? el.value : el.innerText));
}

async function clearComposer(page, { box: sel, actionTimeout }) {
  const box = page.locator(sel).first();
  if (!(await box.count())) return 0;
  if (await box.evaluate((el) => el.tagName === "TEXTAREA")) {
    await box.evaluate((el) => {
      Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value").set.call(el, "");
      el.dispatchEvent(new Event("input", { bubbles: true }));
    });
    await page.waitForTimeout(300);
    return (await box.evaluate((el) => el.value)).trim().length;
  }
  try { await box.click({ timeout: actionTimeout }); } catch { await box.evaluate((el) => el.focus()); }
  await page.keyboard.press("Control+A");
  await page.keyboard.press("Delete");
  await page.waitForTimeout(300);
  return (await box.evaluate((el) => (el.value !== undefined ? el.value : el.innerText))).trim().length;
}

async function clickPost(page, { box: boxSel, button, buttonLabel, timeout, actionTimeout }) {
  const all = page.locator(button);
  const btn = (buttonLabel ? all.filter({ hasText: new RegExp(`^\\s*${buttonLabel}\\s*$`, "i") }) : all).first();
  await btn.waitFor({ state: "attached", timeout });
  if (await btn.isDisabled()) return { clicked: false, reason: "Post button disabled" };
  // A click that times out in Playwright's checks was never sent, so the direct click cannot double post.
  try { await btn.click({ timeout: actionTimeout }); } catch { await btn.evaluate((el) => el.click()); }
  const box = page.locator(boxSel).first();
  const t0 = Date.now();
  while (Date.now() - t0 < timeout) {  // posted = the box is gone (window) or empty again (home page)
    if (!(await box.count()) || !(await box.evaluate((el) => (el.value !== undefined ? el.value : el.innerText))).trim()) return { clicked: true, closed: true };
    await page.waitForTimeout(500);
  }
  return { clicked: true, closed: false };
}

async function findPostUrl(page, { baseUrl, handle, head, timeout, waitUntil }) {
  await page.goto(`${baseUrl}/${handle}`, { timeout, waitUntil });
  await page.locator("article").first().waitFor({ state: "visible", timeout });
  await page.waitForTimeout(1500);
  return await page.evaluate((head) => {
    const n = (s) => s.replace(/[​-‍⁠﻿]/g, "").replace(/\s+/g, " ").trim();
    for (const a of document.querySelectorAll("article")) {
      if (/\bPinned\b/.test(a.innerText.split("\n").slice(0, 3).join(" "))) continue;
      const t = n((a.querySelector('[data-testid="tweetText"]') || a.querySelector('div[dir="auto"][lang]') || {}).innerText || "");
      if (t.startsWith(head)) {
        const link = [...a.querySelectorAll('a[href*="/status/"]')].find((l) => l.querySelector("time"))
          || [...a.querySelectorAll('a[href*="/status/"]')].find((l) => /\/status\/\d+$/.test(l.getAttribute("href") || ""));
        if (link) return link.href;
      }
    }
    return null;
  }, head);
}

// --- tasks (run in the worker) ---
function check(cfg, text) {
  const n = [...text.replace(/https?:\/\/\S+/g, "x".repeat(cfg.platforms.x.link_length))].length;
  if (n > cfg.platforms.x.char_limit) throw new Error(`${n} characters; X limit is ${cfg.platforms.x.char_limit}`);
}
function opts(cfg) {
  const x = cfg.platforms.x;
  const c = (x.composers || {})[x.composer || "inline"];
  if (!c) throw new Error(`platforms.x.composer "${x.composer}" has no entry in platforms.x.composers`);
  // button_label: the button is the one in scope whose own text is exactly this word (X has no test ids since Dec 2026)
  return { url: c.url, box: `${c.scope} ${c.box}`, button: `${c.scope} ${c.button}`, buttonLabel: c.button_label || "", composeUrl: c.url,
    timeout: cfg.browser.navigation_timeout_ms, waitUntil: cfg.browser.wait_until,
    actionTimeout: Math.min(cfg.browser.action_timeout_ms, 5000) };
}

export async function dryRun(session, cfg, { text }, log) {
  check(cfg, text);
  await warnIfHidden(session, log);
  log(`opening the X post box (${cfg.platforms.x.composer || "inline"}) and typing`);
  const t = await typeVerified(session, fillComposer, [{ ...opts(cfg), text }], text, cfg.browser.type_verify_attempts, log);
  // The rehearsal also checks that X took the text: its Post button only enables when it did.
  const ready = t.ok ? await session.run(async (page, { button, buttonLabel }) => {
    const all = page.locator(button);
    const b = (buttonLabel ? all.filter({ hasText: new RegExp(`^\\s*${buttonLabel}\\s*$`, "i") }) : all).first();
    return (await b.count()) ? !(await b.isDisabled()) : null;
  }, [opts(cfg)]) : null;
  log(t.ok ? `text verified after ${t.attempts} attempt(s); Post button ${ready ? "enabled" : ready === false ? "still disabled" : "not found"}; clearing the box` : "text did not match; clearing");
  const left = await session.run(clearComposer, [opts(cfg)]);
  if (t.ok && !ready) throw new Error(`the text is in the box but the Post button is ${ready === false ? "disabled" : "missing"}; X did not take it`);
  return { mode: "dry-run", verified: t.ok, attempts: t.attempts, post_button_ready: ready, cleared: left === 0, diff: t.diff };
}

export async function post(session, cfg, { text, approved }, log) {
  if (!approved) throw new Error("refusing to publish without approval");
  check(cfg, text);
  const handle = cfg.workspace_settings?.accounts?.x?.handle;
  if (!handle) throw new Error("workspace setting accounts.x.handle is empty");
  const head = norm(text).replace(/\s+/g, " ").slice(0, 40);
  const find = { baseUrl: cfg.platforms.x.base_url, handle, head, timeout: cfg.browser.navigation_timeout_ms,
    waitUntil: cfg.browser.wait_until };
  log(`checking @${handle} for the same text (no double posts)`);
  const before = await session.run(findPostUrl, [find]);  // guard against double posting on a rerun
  if (before) { log(`already live: ${before}`); return { mode: "post", posted: false, already_live: true, url: before }; }
  await warnIfHidden(session, log);
  log(`opening the X post box (${cfg.platforms.x.composer || "inline"}) and typing`);
  const t = await typeVerified(session, fillComposer, [{ ...opts(cfg), text }], text, cfg.browser.type_verify_attempts, log);
  if (!t.ok) {
    await session.run(clearComposer, [opts(cfg)]);
    throw new Error(`text could not be typed cleanly: ${JSON.stringify(t.diff)}`);
  }
  log(`text verified after ${t.attempts} attempt(s); clicking Post`);
  const click = await session.run(clickPost, [opts(cfg)], { idempotent: false });
  if (!click.clicked) throw new Error(click.reason);
  log(click.closed ? "posted; looking for the link on the profile" : "clicked Post; the composer did not close, checking the profile");
  let url = null;
  for (let k = 0; k < 3 && !url; k++) url = await session.run(findPostUrl, [find]);
  log(url ? `found ${url}` : "posted, but the link was not found on the profile yet");
  return { mode: "post", posted: true, url, composer_closed: click.closed };
}

// Diagnostics: open the composer and record, every half second, what the page holds. Posts nothing.
async function probeComposer(page, { composeUrl, box: sel, timeout, waitUntil }) {
  const t0 = Date.now();
  const out = [];
  await page.goto(composeUrl, { timeout, waitUntil });
  out.push({ ms: Date.now() - t0, event: "goto done", url: page.url() });
  for (let i = 0; i < 16; i++) {
    out.push({ ms: Date.now() - t0, ...(await page.evaluate((sel) => {
      const b = document.querySelector(sel);
      const r = b ? b.getBoundingClientRect() : null;
      return { vis: document.visibilityState, dialogs: document.querySelectorAll('[role="dialog"]').length,
        boxes: document.querySelectorAll('[data-testid="tweetTextarea_0"]').length, dialogBox: !!b,
        box: r ? `${Math.round(r.width)}x${Math.round(r.height)}` : null, ready: document.readyState };
    }, sel)) });
    await page.waitForTimeout(500);
  }
  const w0 = Date.now();
  try { await page.locator(sel).first().waitFor({ state: "attached", timeout: 8000 });
    out.push({ ms: Date.now() - t0, event: `waitFor visible ok in ${Date.now() - w0} ms` }); }
  catch (e) { out.push({ ms: Date.now() - t0, event: `waitFor failed: ${e.message.split("\n")[0]}` }); }
  return out;
}

export async function probe(session, cfg) {
  return session.runOnce(probeComposer, [opts(cfg)], 60000);
}

// --- metrics: the counters on each post's own page ---
async function readCounters(page, { url, timeout, waitUntil, labels }) {
  await page.goto(url, { timeout, waitUntil });
  await page.locator("article").first().waitFor({ state: "attached", timeout });
  await page.waitForTimeout(1200);
  return await page.evaluate((labels) => {
    const a = document.querySelector("article");
    const num = (s) => { const m = /([\d.,]+)\s*([KkMm]?)/.exec(s || ""); if (!m) return null;
      const v = parseFloat(m[1].replace(/,/g, "")); return Math.round(v * ({ k: 1e3, m: 1e6 }[m[2].toLowerCase()] || 1)); };
    // Counters are in the buttons' labels, e.g. "1 Reply. Reply", "0 reposts. Repost", "3 Likes. Like".
    const tags = [...a.querySelectorAll("button[aria-label], a[aria-label], [role=group][aria-label]")].map((e) => e.getAttribute("aria-label"));
    const out = {};
    for (const [k, word] of Object.entries(labels)) {
      const re = new RegExp(`^([\\d.,]+[KkMm]?)\\s+(?:${word})\\b`, "i");
      const hit = tags.find((t) => re.test(t || ""));
      out[k] = hit ? num(hit) : null;
    }
    const views = tags.find((t) => /\bviews?\b/i.test(t || ""));
    const m = views && /([\d.,]+[KkMm]?)\s+views?/i.exec(views);
    out.impressions = m ? num(m[1]) : null;
    return out;
  }, labels);
}

export async function metrics(session, cfg, { urls }, log) {
  const m = cfg.metrics || {};
  const out = {};
  for (const u of urls) {
    try {
      out[u] = await session.run(readCounters, [{ url: u, timeout: cfg.browser.navigation_timeout_ms, waitUntil: cfg.browser.wait_until,
        labels: m.x_labels || {} }]);
      log(`${u.split("/").pop()}: ${JSON.stringify(out[u])}`);
    } catch (e) { out[u] = { error: String(e.message || e).split("\n")[0] }; log(`${u}: ${out[u].error}`); }
    await new Promise((r) => setTimeout(r, m.pause_ms || 1500));
  }
  return { metrics: out };
}

// --- comments: the replies under a post, and replying to one ---
// Reads the conversation under a post: every article after the post itself (ancestors above it are skipped).
// X draws only what is on screen, so the list is read again after each scroll and merged by status id.
async function readConversation(page, { url, timeout, waitUntil, sel }) {
  await page.goto(url, { timeout, waitUntil });
  await page.locator(sel.article).first().waitFor({ state: "attached", timeout });
  await page.waitForTimeout(1500);
}

async function collectArticles(page, { sel, scrollBy }) {
  const rows = await page.evaluate((sel) => {
    const n = (s) => (s || "").replace(/[​-‍⁠﻿]/g, "").trim();
    const own = /^\/([^/]+)\/status\/(\d+)$/;
    return [...document.querySelectorAll(sel.article)].map((a) => {
      // The post's own link is the date link: /<handle>/status/<id> with nothing after it (Dec 2026 layout); the
      // older layout put a <time> inside it.
      const links = [...a.querySelectorAll('a[href*="/status/"]')];
      const link = links.find((l) => l.querySelector("time")) || links.find((l) => own.test(l.getAttribute("href") || ""));
      const m = link ? own.exec(new URL(link.href).pathname) : null;
      const handle = m ? m[1] : null;
      let name = null;
      const user = a.querySelector(sel.user);
      if (user) name = n((user.querySelector("span") || user).innerText.split("\n")[0]);
      if (!name && handle) {
        const nl = [...a.querySelectorAll(`a[href="/${handle}"]`)].map((x) => n(x.innerText)).find((t) => t && !t.startsWith("@"));
        name = nl || null;
      }
      const textEl = a.querySelector(sel.text);
      const ts = /"timestamp":(\d{12,14})/.exec(a.innerHTML);
      const time = (a.querySelector("time") || {}).dateTime || (ts ? new Date(Number(ts[1])).toISOString() : null);
      const ad = !!sel.ad_marker && [...a.querySelectorAll("span")].some((x) => n(x.innerText) === sel.ad_marker);
      return { id: m ? m[2] : null, handle, name, url: link ? link.href.split("?")[0] : null,
        text: textEl ? n(textEl.innerText) : "", time, time_text: link && !link.querySelector("time") ? n(link.innerText) : null, ad };
    });
  }, sel);
  if (scrollBy) { await page.evaluate((y) => window.scrollBy(0, y), scrollBy); }
  return rows;
}

// Replies under `url` (a status link). Returns {post_id, comments:[...]} in page order.
async function conversation(session, cfg, url, log) {
  const c = cfg.comments || {}, xc = c.x || {};
  const sel = { article: "article", user: '[data-testid="User-Name"]', text: '[data-testid="tweetText"], div[dir="auto"][lang]',
    ad_marker: "Ad", ...(xc.selectors || {}) };
  const postId = (/status\/(\d+)/.exec(url) || [])[1];
  if (!postId) throw new Error(`not a post link: ${url}`);
  const me = (cfg.workspace_settings?.accounts?.x?.handle || "").toLowerCase();
  await session.run(readConversation, [{ url, timeout: cfg.browser.navigation_timeout_ms, waitUntil: cfg.browser.wait_until, sel }]);
  const seen = new Map(), before = new Set();
  let focal = false;
  const scrolls = Number(xc.scrolls ?? 4);
  for (let k = 0; k <= scrolls; k++) {
    const rows = await session.run(collectArticles, [{ sel, scrollBy: k < scrolls ? Number(xc.scroll_px || 1600) : 0 }]);
    let added = 0;
    for (const r of rows) {
      if (!r.id || r.ad) continue;
      if (r.id === postId) { focal = true; continue; }
      if (!focal) { before.add(r.id); continue; }  // a post this one replies to, drawn above it
      if (before.has(r.id)) continue;
      if (seen.has(r.id)) { const o = seen.get(r.id); o.time ||= r.time; o.text ||= r.text; o.name ||= r.name; continue; }
      seen.set(r.id, r); added++;
    }
    if (k > 0 && !added) break;  // nothing new after a scroll: the end of the conversation
    await new Promise((res) => setTimeout(res, Number(c.pause_ms || 1500) / 2));
  }
  if (!focal) log(`${postId}: the post itself was not found on its page; replies may be missing`);
  // Parent: a reply drawn right after someone else's reply, by the owner, is taken as the answer to it; all others
  // are counted as replies to the post (X does not mark the parent in the page).
  const list = [...seen.values()];
  let prev = null;
  const out = list.map((r) => {
    const mine = !!me && (r.handle || "").toLowerCase() === me;
    const parent = mine && prev && !prev.mine ? prev.id : postId;
    const row = { external_id: r.id, url: r.url, parent_external_id: parent, author_name: r.name,
      author_handle: r.handle, author_url: r.handle ? `${cfg.platforms.x.base_url}/${r.handle}` : null,
      author_is_me: mine, text: r.text, posted_at: r.time, time_text: r.time_text };
    prev = { id: r.id, mine };
    return row;
  });
  return { post_id: postId, focal_found: focal, comments: out };
}

// Read-only look at a post page: what it holds a few seconds after opening (for a changed layout). Posts nothing.
async function probePage(page, { url, timeout, waitUntil }) {
  await page.goto(url, { timeout, waitUntil });
  const out = [];
  for (let i = 0; i < 2; i++) {
    await page.waitForTimeout(3000);
    out.push(await page.evaluate(() => ({ url: location.href, title: document.title, vis: document.visibilityState,
      articles: document.querySelectorAll("article").length, tweets: document.querySelectorAll('article[data-testid="tweet"]').length,
      cells: document.querySelectorAll('[data-testid="cellInnerDiv"]').length, text: (document.body.innerText || "").slice(0, 300),
      detail: [...document.querySelectorAll("article")].slice(0, 4).map((a) => ({
        attrs: [...a.attributes].map((x) => `${x.name}=${x.value.slice(0, 60)}`),
        testids: [...new Set([...a.querySelectorAll("[data-testid]")].map((e) => e.getAttribute("data-testid")))].slice(0, 30),
        links: [...a.querySelectorAll("a[href]")].map((l) => l.getAttribute("href")).slice(0, 12),
        times: [...a.querySelectorAll("time")].map((t) => t.dateTime), text: a.innerText.slice(0, 200),
        html: a.outerHTML.replace(/ class="[^"]*"/g, "").replace(/<svg[\s\S]*?<\/svg>/g, "<svg/>").replace(/ style="[^"]*"/g, "").slice(0, 6000) })),
      editors: [...document.querySelectorAll('[contenteditable="true"], textarea, [role="textbox"]')].map((e) => ({ tag: e.tagName,
        attrs: [...e.attributes].map((x) => `${x.name}=${x.value.slice(0, 50)}`), inMain: !!e.closest("main"), inArticle: !!e.closest("article"),
        outer: (e.closest("form") || e.parentElement.parentElement.parentElement).outerHTML.replace(/ class="[^"]*"/g, "").replace(/<svg[\s\S]*?<\/svg>/g, "<svg/>").slice(0, 2500) })),
      buttons: [...document.querySelectorAll("main button")].map((b) => `${(b.innerText || "").trim().slice(0, 20)}|${b.getAttribute("aria-label") || ""}|${b.getAttribute("data-testid") || ""}|${b.disabled}`).filter((t) => /reply|post/i.test(t)).slice(0, 20),
      main: (() => { const m = document.querySelector("main"); return m ? [...new Set([...m.querySelectorAll("[data-testid]")].map((e) => e.getAttribute("data-testid")))].slice(0, 60) : null; })() })));
  }
  return out;
}

export async function comments(session, cfg, { urls, probe }, log) {
  if (probe) return await session.runOnce(probePage, [{ url: urls[0], timeout: cfg.browser.navigation_timeout_ms,
    waitUntil: cfg.browser.wait_until }], 90000);
  const out = {};
  for (const u of urls || []) {
    try {
      out[u] = await conversation(session, cfg, u, log);
      log(`${out[u].post_id}: ${out[u].comments.length} replies (${out[u].comments.filter((x) => x.author_is_me).length} yours)`);
    } catch (e) { out[u] = { error: String(e.message || e).split("\n")[0] }; log(`${u}: ${out[u].error}`); }
    await new Promise((r) => setTimeout(r, Number(cfg.comments?.pause_ms || 1500)));
  }
  return { comments: out };
}

// The reply box on a comment's own page. Dec 2026 layout: a plain <textarea> in a form, with a Reply button that
// stays disabled while the box is empty. The value is set through the textarea's own setter so React sees it, which
// also works in a background tab where Playwright's visibility checks stall.
async function fillReply(page, { url, box: sel, text, timeout, waitUntil }) {
  await page.goto(url, { timeout, waitUntil });  // always a fresh box
  const box = page.locator(sel).first();
  await box.waitFor({ state: "attached", timeout });
  return await box.evaluate((el, t) => {
    el.focus();
    if (el.tagName === "TEXTAREA") {
      Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value").set.call(el, t);
      el.dispatchEvent(new Event("input", { bubbles: true }));
      return el.value;
    }
    document.execCommand("selectAll"); document.execCommand("insertText", false, t);  // older contenteditable box
    return el.innerText;
  }, text).then(async (v) => { await page.waitForTimeout(600); return v; });
}

async function clearReply(page, { box: sel }) {
  const box = page.locator(sel).first();
  if (!(await box.count())) return 0;
  return await box.evaluate((el) => {
    if (el.tagName === "TEXTAREA") {
      Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value").set.call(el, "");
      el.dispatchEvent(new Event("input", { bubbles: true }));
      return el.value.length;
    }
    el.focus(); document.execCommand("selectAll"); document.execCommand("delete");
    return el.innerText.trim().length;
  });
}

async function replyButtonState(page, { box: sel, button }) {
  const form = page.locator(sel).first().locator("xpath=ancestor::form[1]");
  const btn = (await form.count()) ? form.getByRole("button", { name: new RegExp(`^${button}$`, "i") }).first() : null;
  if (!btn || !(await btn.count())) return { found: false };
  return { found: true, disabled: await btn.isDisabled() };
}

async function clickReply(page, { box: sel, button, timeout, actionTimeout }) {
  const box = page.locator(sel).first();
  const btn = box.locator("xpath=ancestor::form[1]").getByRole("button", { name: new RegExp(`^${button}$`, "i") }).first();
  if (!(await btn.count())) return { clicked: false, reason: `no "${button}" button next to the reply box` };
  if (await btn.isDisabled()) return { clicked: false, reason: "the Reply button is disabled; X did not take the text" };
  // A click that times out in Playwright's checks was never sent, so the direct click cannot reply twice.
  try { await btn.click({ timeout: actionTimeout }); } catch { await btn.evaluate((el) => el.click()); }
  const t0 = Date.now();
  while (Date.now() - t0 < timeout) {  // sent = the box is empty again
    if (!(await box.count()) || !(await box.inputValue().catch(() => box.innerText())).trim()) return { clicked: true, closed: true };
    await page.waitForTimeout(500);
  }
  return { clicked: true, closed: false };
}

// Reply to one comment: open the comment's own page, put the text in its reply box, read it back. Clicks Reply
// only when approved is true; otherwise clears the box and reports what would have been sent (a rehearsal).
export async function reply(session, cfg, { comment_url, text, approved }, log) {
  if (!comment_url) throw new Error("comment_url is missing");
  check(cfg, text);
  const xc = cfg.comments?.x || {};
  const o = { url: comment_url, box: xc.reply_box || 'main form textarea', button: xc.reply_button_label || "reply",
    timeout: cfg.browser.navigation_timeout_ms, waitUntil: cfg.browser.wait_until,
    actionTimeout: Math.min(cfg.browser.action_timeout_ms, 5000) };
  const head = norm(text).replace(/\s+/g, " ").slice(0, 40);
  const mine = async () => (await conversation(session, cfg, comment_url, log)).comments
    .find((c) => c.author_is_me && norm(c.text).replace(/\s+/g, " ").startsWith(head));
  if (approved) {
    const before = await mine();  // a rerun never answers twice
    if (before) { log(`already answered: ${before.url}`); return { mode: "reply", posted: false, already_live: true, url: before.url }; }
  }
  await warnIfHidden(session, log);
  log("opening the comment and typing the reply");
  const t = await typeVerified(session, fillReply, [{ ...o, text }], text, cfg.browser.type_verify_attempts, log);
  const btn = await session.run(replyButtonState, [o]);
  log(`Reply button: ${btn.found ? (btn.disabled ? "found, disabled" : "found, enabled") : "not found"}`);
  if (!t.ok || !approved) {
    const left = await session.run(clearReply, [o]);
    log(t.ok ? "rehearsal: text verified; box cleared, nothing sent" : "text did not match; box cleared");
    if (!t.ok && approved) throw new Error(`text could not be typed cleanly: ${JSON.stringify(t.diff)}`);
    return { mode: "rehearsal", verified: t.ok, attempts: t.attempts, cleared: left === 0, diff: t.diff,
      button_found: btn.found, button_enabled: btn.found && !btn.disabled, would: `click Reply under ${comment_url}` };
  }
  log(`text verified after ${t.attempts} attempt(s); clicking Reply`);
  const click = await session.run(clickReply, [o], { idempotent: false });
  if (!click.clicked) { await session.run(clearReply, [o]); throw new Error(click.reason); }
  let found = null;
  for (let k = 0; k < 3 && !found; k++) { await new Promise((r) => setTimeout(r, 2000)); found = await mine(); }
  log(found ? `reply live: ${found.url}` : "replied, but the reply was not found on the page yet");
  return { mode: "reply", posted: true, url: found ? found.url : null, composer_closed: click.closed };
}
