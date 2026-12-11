// LinkedIn feed post. dry-run types, verifies and discards (nothing posted or saved). Live posting comes next.
// Every locator is scoped to the post window (settings: platforms.linkedin.composer). The messaging pane has an
// editable box as well, and Enter sends there, so an unscoped "first textbox" is never used.
import { norm, typeVerified, warnIfHidden } from "./common.mjs";

async function fill(page, { feedUrl, composeUrl, text, timeout, waitUntil, actionTimeout, openButton, box: sel, input }) {
  const box = page.locator(sel).first();
  // LinkedIn's editor (Tiptap) keeps a post as one paragraph with newline characters. Its own API sets the text
  // in one step and works in a background tab, where simulated Enter keys are ignored.
  const viaEditor = async (t) => box.evaluate((el, t) => {
    if (!el.editor) return false;
    el.editor.commands.setContent({ type: "doc", content: t ? [{ type: "paragraph", content: [{ type: "text", text: t }] }] : [] }, true);
    return true;
  }, t);
  const read = () => box.evaluate((el) => (el.editor ? el.editor.getText() : el.innerText).replace(/\n$/, ""));
  if (await box.count()) await viaEditor("").catch(() => {});  // empty a leftover box: no "Leave?" prompt
  await page.goto(composeUrl || feedUrl, { timeout, waitUntil });
  try { await box.waitFor({ state: "attached", timeout: composeUrl ? 10000 : 1 }); } catch {
    if (composeUrl) await page.goto(feedUrl, { timeout, waitUntil });
    const open = page.getByRole("button", { name: new RegExp(openButton, "i") }).first();
    await open.waitFor({ state: "attached", timeout });
    try { await open.click({ timeout: actionTimeout }); } catch { await open.evaluate((el) => el.click()); }
  }
  try { await box.waitFor({ state: "attached", timeout }); }
  catch { throw new Error(`the post window opened but no box matched ${sel}; LinkedIn may have changed its page (settings: platforms.linkedin.composer)`); }
  if (input !== "keyboard" && await viaEditor(text)) {
    await page.waitForTimeout(400);
    return await read();
  }
  // Fallback: type it.
  try { await box.click({ timeout: actionTimeout }); } catch { await box.evaluate((el) => el.focus()); }
  await page.keyboard.press("Control+A");
  await page.keyboard.press("Delete");
  const lines = text.split("\n");
  for (let i = 0; i < lines.length; i++) {
    if (lines[i]) await page.keyboard.insertText(lines[i]);
    if (i < lines.length - 1) { await page.keyboard.press("Shift+Enter"); await page.waitForTimeout(120); }
  }
  let got = "";
  for (let k = 0; k < 6 && !got.trim(); k++) { await page.waitForTimeout(500); got = await read(); }
  return got;
}

async function discard(page, { actionTimeout, box: sel, discardButton }) {
  const box = page.locator(sel).first();
  if (!(await box.count())) return true;
  await box.evaluate((el) => el.editor && el.editor.commands.clearContent(true)).catch(() => {});  // nothing left to save
  await page.keyboard.press("Escape");
  const btn = page.getByRole("button", { name: new RegExp(`^${discardButton}$`, "i") }).first();
  if (await btn.count()) {
    try { await btn.click({ timeout: actionTimeout }); } catch { await btn.evaluate((el) => el.click()); }
  }
  await page.waitForTimeout(800);
  return (await page.locator(sel).count()) === 0;
}

function opts(cfg) {
  const li = cfg.platforms.linkedin, c = li.composer || {};
  return { feedUrl: li.feed_url, composeUrl: c.url, timeout: cfg.browser.navigation_timeout_ms, waitUntil: cfg.browser.wait_until,
    actionTimeout: Math.min(cfg.browser.action_timeout_ms, 5000), openButton: c.open_button,
    box: `${c.scope} ${c.box}`, discardButton: c.discard_button, input: c.input };
}

export async function dryRun(session, cfg, { text }, log) {
  const lim = cfg.platforms.linkedin.char_limit;
  if (text.length > lim) throw new Error(`${text.length} characters; LinkedIn limit is ${lim}`);
  await warnIfHidden(session, log);
  log("opening the LinkedIn post window and typing");
  const t = await typeVerified(session, fill, [{ ...opts(cfg), text }], text, cfg.browser.type_verify_attempts, log);
  log(t.ok ? `text verified after ${t.attempts} attempt(s); discarding the draft` : "text did not match; discarding");
  const discarded = await session.run(discard, [opts(cfg)]);
  return { mode: "dry-run", verified: t.ok, attempts: t.attempts, discarded, diff: t.diff };
}

// --- live posting ---
function profileOf(cfg) {
  const p = cfg.workspace_settings?.accounts?.linkedin?.profile;
  if (!p) throw new Error("workspace setting accounts.linkedin.profile is empty");
  return p;
}

// The activity page lists each post with a "View analytics" link that carries its id; the post text sits in the
// same block. Returns the link of the newest post whose text starts like `head`.
async function findPostUrl(page, { activityUrl, postUrl, head, timeout, waitUntil }) {
  await page.goto(activityUrl, { timeout, waitUntil });
  const sel = 'a[href*="/analytics/post-summary/urn:li:activity:"]';
  await page.locator(sel).first().waitFor({ state: "attached", timeout });
  await page.waitForTimeout(1200);
  const id = await page.evaluate(({ sel, head }) => {
    const n = (s) => s.replace(/[​-‍⁠﻿]/g, "").replace(/\s+/g, " ").trim().toLowerCase();
    for (const a of document.querySelectorAll(sel)) {
      let el = a;
      while (el.parentElement && el.parentElement.querySelectorAll(sel).length === 1) el = el.parentElement;
      if (n(el.innerText).includes(n(head))) return (a.href.match(/activity:(\d+)/) || [])[1] || null;
    }
    return null;
  }, { sel, head });
  return id ? postUrl.replace("{id}", id) : null;
}

async function clickPost(page, { box: sel, scope, postButton, actionTimeout, timeout }) {
  const btn = page.locator(scope).getByRole("button", { name: new RegExp(`^${postButton}$`, "i") }).first();
  if (!(await btn.count())) return { clicked: false, reason: `no "${postButton}" button in the post window` };
  if (await btn.isDisabled()) return { clicked: false, reason: "the Post button is disabled; LinkedIn did not take the text" };
  try { await btn.click({ timeout: actionTimeout }); } catch { await btn.evaluate((el) => el.click()); }
  const t0 = Date.now();
  while (Date.now() - t0 < timeout) {  // posted = the post window is gone
    if (!(await page.locator(sel).count())) return { clicked: true, closed: true };
    await page.waitForTimeout(500);
  }
  return { clicked: true, closed: false };
}

export async function post(session, cfg, { text, approved }, log) {
  if (!approved) throw new Error("refusing to publish without approval");
  const li = cfg.platforms.linkedin;
  if (text.length > li.char_limit) throw new Error(`${text.length} characters; LinkedIn limit is ${li.char_limit}`);
  const profile = profileOf(cfg);
  const head = norm(text.split("\n").find((l) => l.trim()) || text).replace(/\s+/g, " ").slice(0, 60);
  const find = { activityUrl: li.activity_url.replace("{profile}", profile), postUrl: li.post_url, head,
    timeout: cfg.browser.navigation_timeout_ms, waitUntil: cfg.browser.wait_until };
  log(`checking in/${profile} activity for the same text (no double posts)`);
  const before = await session.run(findPostUrl, [find]);
  if (before) { log(`already live: ${before}`); return { mode: "post", posted: false, already_live: true, url: before }; }
  await warnIfHidden(session, log);
  log("opening the LinkedIn post window and typing");
  const o = opts(cfg);
  const t = await typeVerified(session, fill, [{ ...o, text }], text, cfg.browser.type_verify_attempts, log);
  if (!t.ok) {
    await session.run(discard, [o]);
    throw new Error(`text could not be typed cleanly: ${JSON.stringify(t.diff)}`);
  }
  log(`text verified after ${t.attempts} attempt(s); clicking Post`);
  const click = await session.run(clickPost, [{ ...o, scope: li.composer.scope, postButton: li.post_button,
    timeout: cfg.browser.navigation_timeout_ms }], { idempotent: false });
  if (!click.clicked) { await session.run(discard, [o]); throw new Error(click.reason); }
  log(click.closed ? "posted; looking for the link on your activity page" : "clicked Post; the window did not close, checking activity");
  let url = null;
  for (let k = 0; k < 3 && !url; k++) url = await session.run(findPostUrl, [find]);
  log(url ? `found ${url}` : "posted, but the link was not on the activity page yet");
  return { mode: "post", posted: true, url, composer_closed: click.closed };
}

// --- metrics: numbers from each post's analytics page ---
async function readAnalytics(page, { url, timeout, waitUntil, before, after }) {
  await page.goto(url, { timeout, waitUntil });
  await page.locator("main").first().waitFor({ state: "attached", timeout });
  const num = (s) => { const m = /^([\d.,]+)\s*([KkMm%]?)$/.exec(s || ""); if (!m) return null;
    const v = parseFloat(m[1].replace(/,/g, "")); if (m[2] === "%") return v;  // a rate such as the email open rate
    return Math.round(v * ({ k: 1e3, m: 1e6 }[m[2].toLowerCase()] || 1)); };
  const read = (parts) => {
    const out = {}; let missing = 0;
    parts.forEach((p, i) => {
      for (const [k, label] of Object.entries(before)) if (p === label && out[k] == null) { out[k] = num(parts[i - 1]); missing += out[k] == null; }
      for (const [k, label] of Object.entries(after)) if (p === label && out[k] == null) { out[k] = num(parts[i + 1]); missing += out[k] == null; }
    });
    return { out, missing };
  };
  // The sections fill in one after another, and a number can show as a dash for a few seconds (an article's email
  // open rate comes last). Keep reading until every label on the page has its number, or about ten seconds.
  let r = { out: {}, missing: 1 };
  for (let t = 0; t < 16; t++) {
    await page.waitForTimeout(t ? 600 : 1500);
    r = read((await page.locator("main").first().innerText()).split(/\n+/).map((s) => s.trim()).filter(Boolean));
    if (!r.missing && Object.keys(r.out).length) break;
  }
  return Object.fromEntries(Object.entries(r.out).filter(([, v]) => v != null));
}

// A link in another form (ugcPost, share, a /posts/ slug): open the post and take the id from its analytics link.
async function activityIdFrom(page, { url, timeout, waitUntil }) {
  await page.goto(url, { timeout, waitUntil });
  const sel = 'a[href*="/analytics/post-summary/urn:li:activity:"]';
  try { await page.locator(sel).first().waitFor({ state: "attached", timeout: 12000 }); } catch { return null; }
  return await page.locator(sel).first().evaluate((a) => (a.href.match(/activity:(\d+)/) || [])[1] || null);
}

// A newsletter edition (a /pulse/ article) opens the same analytics page as a feed post, which adds the article's
// own numbers (views, email sends, open rate) under "Article performance".
export async function newsletterMetrics(session, cfg, { urls }, log) {
  const m = cfg.metrics || {};
  return metrics(session, cfg, { urls, before: { ...(m.linkedin_before || {}), ...(m.newsletter_before || {}) },
    after: { ...(m.linkedin_after || {}), ...(m.newsletter_after || {}) } }, log);
}

export async function metrics(session, cfg, { urls, before, after }, log) {
  const m = cfg.metrics || {}, li = cfg.platforms.linkedin;
  const out = {};
  for (const u of urls) {
    let id = (u.match(/activity[:-](\d+)/) || [])[1];
    if (!id) {
      try { id = await session.run(activityIdFrom, [{ url: u, timeout: cfg.browser.navigation_timeout_ms, waitUntil: cfg.browser.wait_until }]); }
      catch { id = null; }
    }
    if (!id) { out[u] = { error: "could not find this post's analytics link (is it your own post?)" }; log(`${u}: no analytics link`); continue; }
    try {
      out[u] = await session.run(readAnalytics, [{ url: li.analytics_url.replace("{id}", id), timeout: cfg.browser.navigation_timeout_ms,
        waitUntil: cfg.browser.wait_until, before: before || m.linkedin_before || {}, after: after || m.linkedin_after || {} }]);
      if (!Object.keys(out[u]).length) out[u] = { error: "the analytics page showed no numbers" };
      log(`${id}: ${JSON.stringify(out[u])}`);
    } catch (e) { out[u] = { error: String(e.message || e).split("\n")[0] }; log(`${id}: ${out[u].error}`); }
    await new Promise((r) => setTimeout(r, m.pause_ms || 1500));
  }
  return { metrics: out };
}

// --- comments: read the comments under a post, and reply to one ---
// Read-only look at how a post page marks its comments (used once per LinkedIn layout change; posts nothing).
async function probeComments(page, { url, timeout, waitUntil }) {
  await page.goto(url, { timeout, waitUntil });
  await page.locator("main").first().waitFor({ state: "attached", timeout });
  await page.waitForTimeout(3000);
  return await page.evaluate(() => {
    const attrHits = {};
    const sample = [];
    for (const el of document.querySelectorAll("*")) {
      for (const a of el.attributes) {
        if (/urn:li:comment|commentUrn|comment-?id/i.test(a.value) || /comment/i.test(a.name)) {
          const k = `${el.tagName.toLowerCase()}[${a.name}]`;
          attrHits[k] = (attrHits[k] || 0) + 1;
          if (sample.length < 8) sample.push({ tag: el.tagName, attr: a.name, value: a.value.slice(0, 160) });
        }
      }
    }
    const buttons = [...document.querySelectorAll("button")].map((b) => (b.innerText || b.getAttribute("aria-label") || "").trim())
      .filter((t) => /comment|reply|more|previous|load/i.test(t)).slice(0, 30);
    const art = [...document.querySelectorAll("article")].map((a) => ({ cls: a.className.slice(0, 120),
      dataId: a.getAttribute("data-id"), text: a.innerText.slice(0, 160) })).slice(0, 8);
    const strip = (h) => h.replace(/ class="[^"]*"/g, "").replace(/<svg[\s\S]*?<\/svg>/g, "<svg/>").replace(/\s+/g, " ");
    const first = document.querySelector('[componentkey^="replaceableComment_urn:li:comment"], [data-id*="urn:li:comment"], article.comments-comment-entity');
    const nest = [...document.querySelectorAll('[componentkey^="replaceableComment_urn:li:comment"]')].map((e) => ({
      key: e.getAttribute("componentkey").replace("replaceableComment_", ""),
      parent: (e.parentElement.closest('[componentkey^="replaceableComment_urn:li:comment"]') || { getAttribute: () => null }).getAttribute("componentkey"),
      links: [...e.querySelectorAll("a[href]")].map((a) => a.getAttribute("href")).filter((h) => !/\/in\/[^/]+\/?$/.test(h) || true).slice(0, 6),
      text: e.innerText.slice(0, 60), head: e.outerHTML.replace(/ class="[^"]*"/g, "").replace(/<img[^>]*>/g, "<img/>").replace(/<svg[\s\S]*?<\/svg>/g, "").slice(0, 900),
      prev: e.previousElementSibling ? e.previousElementSibling.outerHTML.replace(/ class="[^"]*"/g, "").slice(0, 300) : null,
      chain: (() => { const out = []; let a = e.parentElement; for (let i = 0; i < 9 && a; i++, a = a.parentElement) {
        const cs = getComputedStyle(a); out.push(`${a.tagName.toLowerCase()}${a.getAttribute("role") ? "[" + a.getAttribute("role") + "]" : ""}${a.getAttribute("componentkey") ? "{" + a.getAttribute("componentkey").slice(0, 40) + "}" : ""} ml=${cs.marginLeft} pl=${cs.paddingLeft} pis=${cs.paddingInlineStart}`); } return out; })() }));
    const allButtons = [...document.querySelectorAll("button")].map((b) => (b.innerText || b.getAttribute("aria-label") || "").trim()).filter(Boolean)
      .filter((t) => !/^(Like|Reply|React|Repost|Send|Comment)$/i.test(t)).slice(-25);
    const mr = [...document.querySelectorAll("main *")].filter((e) => e.children.length === 0 && /^Most relevant$/i.test((e.textContent || "").trim()))
      .map((e) => { const chain = []; for (let a = e, i = 0; a && i < 6; a = a.parentElement, i++) chain.push(`${a.tagName.toLowerCase()}${a.getAttribute("role") ? "[" + a.getAttribute("role") + "]" : ""}${a.getAttribute("aria-haspopup") ? "{popup}" : ""}`); return chain.join(" < "); });
    const body = document.body.innerText || "";
    const at = body.search(/\bComments?\b|Most relevant|Most recent/);
    return { mr, nest, allButtons, url: location.href, title: document.title, vis: document.visibilityState, attrHits, sample, buttons, articles: art,
      first: first ? strip(first.outerHTML).slice(0, 9000) : null, bodyLen: body.length, tail: body.slice(-1800), around: body.slice(Math.max(0, at - 200), at + 1500),
      testids: [...new Set([...document.querySelectorAll("[data-testid]")].map((e) => e.getAttribute("data-testid")))].slice(0, 60),
      sdui: [...new Set([...document.querySelectorAll("[data-sdui-screen], [data-sdui-component]")].map((e) => e.getAttribute("data-sdui-screen") || e.getAttribute("data-sdui-component")))].slice(0, 60) };
  });
}

// Open "load more comments" and "see previous replies" a capped number of times. Read-only: these only expand.
async function expandComments(page, { url, timeout, waitUntil, sel, clicks, pauseMs }) {
  if (url) {
    await page.goto(url, { timeout, waitUntil });
    await page.locator("main").first().waitFor({ state: "attached", timeout });
    try { await page.locator(`${sel.comment}, ${sel.comment_list}`).first().waitFor({ state: "attached", timeout: 12000 }); }
    catch { return { comments: 0, clicked: 0, loaded: false }; }  // no comment list: none yet, or the page was slow
  }
  // "Most relevant" can hide comments; switch the list to "Most recent" (a sort menu, read-only).
  let sorted = false;
  if (sel.sort_button) {
    const btn = page.locator("main").getByText(new RegExp(sel.sort_button, "i")).first();
    if (await btn.count()) {
      try { await btn.click({ force: true, timeout: 5000 }); } catch { await btn.evaluate((el) => (el.closest('[role="button"], button') || el).click()); }
      const opt = page.getByRole("menuitem", { name: new RegExp(sel.sort_option.replace(/\$$/, ""), "i") })
        .or(page.getByRole("option", { name: new RegExp(sel.sort_option.replace(/\$$/, ""), "i") })).first();
      try {
        await opt.waitFor({ state: "attached", timeout: 5000 });
        try { await opt.click({ force: true, timeout: 5000 }); } catch { await opt.evaluate((el) => el.click()); }
        sorted = "most recent";
      } catch {
        sorted = "the sort menu did not open: " + await page.evaluate(() => [...document.querySelectorAll('[role="menu"], [role="menuitem"], [role="menuitemradio"], [role="option"], [role="listbox"], [role="dialog"], [aria-expanded="true"]')]
          .map((e) => `${e.getAttribute("role") || e.tagName.toLowerCase()}:${(e.innerText || e.getAttribute("aria-label") || "").trim().replace(/\s+/g, " ").slice(0, 50)}`).join(" | ").slice(0, 600));
      }
      await page.waitForTimeout(pauseMs);
    }
  }
  let clicked = 0;
  for (let k = 0; k < clicks; k++) {
    const hit = await page.evaluate((re) => {
      const r = new RegExp(re, "i");
      const el = [...document.querySelectorAll('main button, main [role="button"]')]
        .find((b) => r.test((b.innerText || b.getAttribute("aria-label") || "").trim()) && !b.dataset.cfClicked);
      if (!el) return false;
      el.dataset.cfClicked = "1";
      el.click();
      return true;
    }, sel.more);
    if (!hit) break;
    clicked++;
    await page.waitForTimeout(pauseMs);
  }
  return { comments: await page.locator(sel.comment).count(), clicked, sorted, loaded: true };
}

async function readComments(page, { sel }) {
  return await page.evaluate((sel) => {
    const n = (s) => (s || "").replace(/[​-‍⁠﻿]/g, "").replace(/[ \t]+\n/g, "\n").trim();
    const boxes = [...document.querySelectorAll(sel.comment)];
    // How deep each comment sits in the page: replies are drawn inside their comment's thread, one level or more
    // deeper than the comments themselves (layout positions are zero in a background tab, so depth is used).
    const depth = (el) => { let d = 0; for (let e = el; e; e = e.parentElement) d++; return d; };
    const lefts = boxes.map((b) => depth(b));
    const minLeft = Math.min(...lefts);
    return boxes.map((b, i) => {
      const key = (b.getAttribute(sel.key_attr) || b.id || "").replace(sel.key_prefix, "");
      const link = b.querySelector(sel.author_link);
      const alt = (b.querySelector("img[alt]") || {}).alt || "";
      const name = ((/^View (.+?)[’']s profile$/.exec(alt) || [])[1] || n((b.innerText || "").split("\n")[0]))
        .replace(/\s+(Verified|Premium)(\s+Profile)?\b.*$/, "").replace(/\s+•.*$/, "").trim() || null;
      const textEl = b.querySelector(sel.text);
      let text = textEl ? n(textEl.innerText) : "";
      text = text.replace(/…\s*more$/, "").trim();
      const time = [...b.querySelectorAll("p")].map((p) => n(p.innerText)).find((t) => new RegExp(sel.time_re).test(t)) || null;
      // The number next to a comment's Reply button is how many replies it has (Dec 2026 layout).
      const rb = b.querySelector(sel.reply_action);
      const rc = rb ? Number((/\d+/.exec(n(rb.parentElement.innerText)) || [0])[0]) : 0;
      return { key, author_name: name, author_url: link ? link.href.split("?")[0] : null, text, time_text: time,
        indent: Math.round(lefts[i] - minLeft), replies: rc };
    });
  }, sel);
}

export async function comments(session, cfg, { urls, probe }, log) {
  const timeout = cfg.browser.navigation_timeout_ms, waitUntil = cfg.browser.wait_until;
  if (probe) return await session.run(probeComments, [{ url: urls[0], timeout, waitUntil }], { timeoutMs: 90000 });
  const cc = cfg.comments || {}, lc = cc.linkedin || {};
  const sel = { comment: '[componentkey^="replaceableComment_urn:li:comment:"]', key_attr: "componentkey", key_prefix: "replaceableComment_",
    author_link: 'a[href*="/in/"], a[href*="/company/"]', text: '[data-testid="expandable-text-box"]',
    time_re: "^\\d+\\s*(s|m|h|d|w|mo|yr|y)\\b", reply_action: 'button[aria-label="Reply"]', comment_list: '[data-testid*="commentList"]', sort_button: "^most relevant$", sort_option: "^most recent$", more: "load more comments|see previous replies|load previous replies|show more comments|view more comments|more replies",
    ...(lc.selectors || {}) };
  const me = (cfg.workspace_settings?.accounts?.linkedin?.profile || "").toLowerCase();
  const out = {};
  for (const u of urls || []) {
    try {
      const ex = await session.run(expandComments, [{ url: u, timeout, waitUntil, sel, clicks: Number(cc.load_more_clicks ?? 5),
        pauseMs: Number(cc.pause_ms || 1500) }], { timeoutMs: 120000 });
      const rows = ex.comments ? await session.run(readComments, [{ sel }]) : [];
      // LinkedIn draws a comment and its replies as one flat list (no nesting in the page). A comment shows its reply
      // count next to its Reply button, and its replies follow it once expanded, so the next `replies` entries
      // belong to it. A deeper page structure, if LinkedIn adds one, is used first.
      let top = null, owed = 0;
      const list = rows.filter((r) => r.key).map((r) => {
        const m = /urn:li:comment:\((\w+):(\d+),(\d+)\)/.exec(r.key);
        const postUrn = m ? `urn:li:${m[1]}:${m[2]}` : null;
        const isReply = !!top && (r.indent > 0 || (owed > 0 && !r.replies));
        const parent = isReply ? top : postUrn;
        if (isReply) owed--; else { top = r.key; owed = r.replies || 0; }
        const slug = ((r.author_url || "").match(/\/in\/([^/]+)/) || [])[1] || "";
        return { external_id: r.key, url: postUrn ? `${cfg.platforms.linkedin.base_url}/feed/update/${postUrn}/?commentUrn=${encodeURIComponent(r.key)}` : null,
          parent_external_id: parent, author_name: r.author_name, author_url: r.author_url,
          author_is_me: !!me && decodeURIComponent(slug).toLowerCase() === me, text: r.text, posted_at: null, time_text: r.time_text,
          indent: r.indent };
      });
      const uniq = [...new Map(list.map((x) => [x.external_id, x])).values()];
      out[u] = { comments: uniq, expanded: ex.clicked, sorted: ex.sorted, loaded: ex.loaded !== false };
      log(`${u.split("/").filter(Boolean).pop().slice(0, 50)}: ${uniq.length} comments (${uniq.filter((x) => x.author_is_me).length} yours, ${ex.clicked} expanded${ex.sorted ? `, sort: ${ex.sorted}` : ""})`);
    } catch (e) { out[u] = { error: String(e.message || e).split("\n")[0] }; log(`${u}: ${out[u].error}`); }
    await new Promise((r) => setTimeout(r, Number(cc.pause_ms || 1500)));
  }
  return { comments: out };
}

// --- replying to a comment ---
// Open the comment's page and its reply box (the Reply action under the comment; this only opens the box). The
// new editor is marked so later steps find the same one. Returns what the box holds (LinkedIn may start it with a
// mention of the person being answered).
async function openReplyBox(page, { url, key, sel, timeout, waitUntil, probe }) {
  await page.goto(url, { timeout, waitUntil });
  const box = page.locator(`[${sel.key_attr}="${sel.key_prefix}${key}"]`).first();
  await box.waitFor({ state: "attached", timeout });
  await page.waitForTimeout(1500);  // the post's own comment box loads late; count only after it is there
  const before = await page.locator(sel.editor).count();
  await box.locator(sel.reply_action).first().evaluate((el) => el.click());
  const t0 = Date.now();
  while (Date.now() - t0 < 10000 && !(await page.locator(sel.reply_editor).count())) await page.waitForTimeout(300);
  await page.waitForTimeout(500);
  return await page.evaluate(({ sel, before, probe }) => {
    const all = [...document.querySelectorAll(sel.editor)];
    const eds = [...document.querySelectorAll(sel.reply_editor)];
    const ed = eds[eds.length - 1] || null;  // the reply box that just opened
    if (!ed) return { opened: false, editors: all.length, before,
      seen: probe ? all.map((e) => `${e.getAttribute("aria-label")}|${e.getAttribute("aria-placeholder")}|${(e.getAttribute("componentkey") || "").slice(0, 40)}`) : undefined };
    document.querySelectorAll("[data-cf-reply]").forEach((e) => e.removeAttribute("data-cf-reply"));
    ed.setAttribute("data-cf-reply", "1");
    let scope = ed;
    while (scope.parentElement && ![...scope.querySelectorAll("button")].some((b) => new RegExp(sel.submit_re, "i").test((b.innerText || "").trim()))) scope = scope.parentElement;
    const out = { opened: true, editors: eds.length, tiptap: !!ed.editor, text: ed.editor ? ed.editor.getText() : ed.innerText,
      submit: [...scope.querySelectorAll("button")].filter((b) => new RegExp(sel.submit_re, "i").test((b.innerText || "").trim())).map((b) => ({ text: b.innerText.trim(), disabled: b.disabled })) };
    if (probe) {
      let up = ed; for (let i = 0; i < 7 && up.parentElement; i++) up = up.parentElement;
      out.inComment = ed.closest(`[${sel.key_attr}^="${sel.key_prefix}"]`)?.getAttribute(sel.key_attr) || null;
      out.before = before;
      out.near = [...up.querySelectorAll("button, [role=button]")].map((b) => `${(b.innerText || "").trim().slice(0, 20)}|${b.getAttribute("aria-label") || ""}|${b.disabled}|${b.getAttribute("type") || ""}`);
      out.editorAttrs = [...ed.attributes].map((x) => `${x.name}=${x.value.slice(0, 60)}`);
      scope = up;
    }
    if (probe) out.html = scope.outerHTML.replace(/ class="[^"]*"/g, "").replace(/<svg[\s\S]*?<\/svg>/g, "").replace(/<img[^>]*>/g, "<img/>").slice(0, 3000);
    return out;
  }, { sel, before, probe });
}

// Put `text` after whatever the box starts with (a mention), and return the box's full text.
async function typeReply(page, { sel, text }) {
  const ed = page.locator("[data-cf-reply]").first();
  if (!(await ed.count())) throw new Error("the reply box is gone");
  return await ed.evaluate((el, t) => {
    if (el.editor) {
      const start = el.getAttribute("data-cf-start");
      if (start === null) el.setAttribute("data-cf-start", el.editor.getText());
      const base = el.getAttribute("data-cf-start") || "";
      // Keep the mention node LinkedIn put first; replace everything after it.
      const doc = el.editor.getJSON();
      const para = (doc.content || [])[0] || { type: "paragraph", content: [] };
      const keep = (para.content || []).filter((n) => n.type !== "text" || !base || false).slice(0, base ? 1 : 0);
      const content = [...keep, { type: "text", text: (keep.length ? " " : "") + t }];
      el.editor.commands.setContent({ type: "doc", content: [{ type: "paragraph", content }] }, true);
      el.editor.commands.focus("end");
      return el.editor.getText();
    }
    el.focus();
    document.execCommand("selectAll"); document.execCommand("insertText", false, t);
    return el.innerText;
  }, text).then(async (v) => { await page.waitForTimeout(500); return v; });
}

async function replySubmitState(page, { sel }) {
  return await page.evaluate((sel) => {
    const ed = document.querySelector("[data-cf-reply]");
    if (!ed) return { found: false };
    let scope = ed;
    const re = new RegExp(sel.submit_re, "i");
    while (scope.parentElement && ![...scope.querySelectorAll("button")].some((b) => re.test((b.innerText || "").trim()))) scope = scope.parentElement;
    const b = [...scope.querySelectorAll("button")].find((x) => re.test((x.innerText || "").trim()));
    return b ? { found: true, disabled: b.disabled, label: b.innerText.trim() } : { found: false };
  }, sel);
}

async function clickReplySubmit(page, { sel, timeout }) {
  const st = await replySubmitState(page, { sel });
  if (!st.found) return { clicked: false, reason: "no Reply button next to the reply box" };
  if (st.disabled) return { clicked: false, reason: "the Reply button is disabled; LinkedIn did not take the text" };
  await page.evaluate((sel) => {
    const ed = document.querySelector("[data-cf-reply]");
    let scope = ed;
    const re = new RegExp(sel.submit_re, "i");
    while (scope.parentElement && ![...scope.querySelectorAll("button")].some((b) => re.test((b.innerText || "").trim()))) scope = scope.parentElement;
    [...scope.querySelectorAll("button")].find((x) => re.test((x.innerText || "").trim())).click();
  }, sel);
  const t0 = Date.now();
  while (Date.now() - t0 < timeout) {  // sent = the box is empty or gone
    const left = await page.evaluate(() => { const e = document.querySelector("[data-cf-reply]");
      return e ? (e.editor ? e.editor.getText() : e.innerText).trim().length : 0; });
    if (!left) return { clicked: true, closed: true };
    await page.waitForTimeout(500);
  }
  return { clicked: true, closed: false };
}

async function clearReplyBox(page) {
  return await page.evaluate(() => {
    const e = document.querySelector("[data-cf-reply]");
    if (!e) return 0;
    if (e.editor) e.editor.commands.clearContent(true);
    else { e.focus(); document.execCommand("selectAll"); document.execCommand("delete"); }
    return (e.editor ? e.editor.getText() : e.innerText).trim().length;
  });
}

function replySel(cfg) {
  const lc = cfg.comments?.linkedin || {};
  return { key_attr: "componentkey", key_prefix: "replaceableComment_", reply_action: 'button[aria-label="Reply"]',
    editor: 'main [contenteditable="true"]', reply_editor: 'main [contenteditable="true"][aria-placeholder^="Add a reply"]', submit_re: "^reply$", ...(lc.selectors || {}), ...(lc.reply || {}) };
}

// Reply to one comment. Types the text after LinkedIn's own mention, reads it back, and clicks Reply only when
// approved is true; otherwise clears the box (a rehearsal). `comment_id` is the comment urn.
export async function reply(session, cfg, { comment_url, comment_id, text, approved, probe }, log) {
  if (!comment_url || !comment_id) throw new Error("comment_url and comment_id are needed");
  const lim = cfg.comments?.linkedin?.reply_char_limit || 1250;
  if (text && text.length > lim) throw new Error(`${text.length} characters; the reply limit is ${lim}`);
  const sel = replySel(cfg);
  const o = { url: comment_url, key: comment_id, sel, timeout: cfg.browser.navigation_timeout_ms, waitUntil: cfg.browser.wait_until, probe };
  const head = norm(text || "").replace(/\s+/g, " ").slice(0, 40);
  if (approved) {  // a rerun never answers twice
    const r = await comments(session, cfg, { urls: [comment_url] }, log);
    const got = (r.comments[comment_url] || {}).comments || [];
    const dup = got.find((c) => c.author_is_me && c.parent_external_id === comment_id && norm(c.text).replace(/\s+/g, " ").includes(head));
    if (dup) { log(`already answered: ${dup.url}`); return { mode: "reply", posted: false, already_live: true, url: dup.url }; }
  }
  await warnIfHidden(session, log);
  log("opening the comment and its reply box");
  const box = await session.run(openReplyBox, [o], { timeoutMs: 90000 });
  if (!box.opened) { if (probe) return box; throw new Error("the reply box did not open under this comment"); }
  log(`reply box open${box.text ? `, starting with "${box.text.slice(0, 40)}"` : ""}`);
  if (probe) { const left = await session.run(clearReplyBox, []); return { ...box, cleared: left === 0 }; }
  let typed = "", ok = false, k = 0;
  for (k = 1; k <= cfg.browser.type_verify_attempts && !ok; k++) {
    typed = await session.run(typeReply, [{ sel, text }]);
    ok = norm(typed).endsWith(norm(text));
    if (!ok) log(`typed text differs on attempt ${k}: box ends with "${norm(typed).slice(-40)}"`);
  }
  const st = await session.run(replySubmitState, [{ sel }]);
  log(`Reply button: ${st.found ? (st.disabled ? "found, disabled" : "found, enabled") : "not found"}`);
  if (!ok || !approved) {
    const left = await session.run(clearReplyBox, []);
    log(ok ? "rehearsal: text verified; box cleared, nothing sent" : "text did not match; box cleared");
    if (!ok && approved) throw new Error("text could not be typed cleanly");
    return { mode: "rehearsal", verified: ok, attempts: k - 1, cleared: left === 0, box_text: typed.slice(0, 300),
      button_found: st.found, button_enabled: st.found && !st.disabled, would: `click Reply under ${comment_id}` };
  }
  log("text verified; clicking Reply");
  const click = await session.run(clickReplySubmit, [{ sel, timeout: cfg.browser.navigation_timeout_ms }], { idempotent: false });
  if (!click.clicked) { await session.run(clearReplyBox, []); throw new Error(click.reason); }
  let url = null;
  for (let j = 0; j < 3 && !url; j++) {
    await new Promise((r) => setTimeout(r, 2500));
    const r = await comments(session, cfg, { urls: [comment_url] }, log);
    const mine = ((r.comments[comment_url] || {}).comments || []).find((c) => c.author_is_me && norm(c.text).replace(/\s+/g, " ").includes(head));
    url = mine ? mine.url : null;
  }
  log(url ? `reply live: ${url}` : "replied, but the reply was not found on the page yet");
  return { mode: "reply", posted: true, url, composer_closed: click.closed };
}
