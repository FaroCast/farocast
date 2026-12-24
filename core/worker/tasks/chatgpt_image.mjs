// ChatGPT image: in the worker's own tab group, opens a new ChatGPT chat with the owner's logged-in account, types
// the prompt, waits until the picture is finished and saves it into the folder Studio named (args.out_dir).
// Selectors and timings are settings (images.providers.chrome). Nothing is posted anywhere. imageChat is shared with
// the Gemini task (gemini_image.mjs).
import fs from "node:fs";
import path from "node:path";
import { norm, warnIfHidden } from "./common.mjs";

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const EXT = { "image/png": ".png", "image/jpeg": ".jpg", "image/jpg": ".jpg", "image/webp": ".webp", "image/gif": ".gif" };

// --- page functions (run inside the browser tab; may use only their arguments) ---

export async function openChat(page, { url, timeout, waitUntil, box }) {
  await page.goto(url, { timeout, waitUntil });
  try { await page.locator(box).first().waitFor({ state: "attached", timeout }); }
  catch { return { ready: false, url: page.url(), title: await page.title() }; }
  return { ready: true, url: page.url() };
}

// ChatGPT's prompt box is a ProseMirror editor (a textarea on some layouts). insertText goes through the editor's
// own input handling and works in a background tab; the keyboard is the fallback.
export async function typePrompt(page, { box, text, keyboard, actionTimeout }) {
  const b = page.locator(box).first();
  try { await b.click({ timeout: actionTimeout }); } catch { await b.evaluate((el) => el.focus()); }
  if (await b.evaluate((el) => el.tagName === "TEXTAREA")) {
    await b.evaluate((el, t) => {
      Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value").set.call(el, t);
      el.dispatchEvent(new Event("input", { bubbles: true }));
    }, text);
  } else if (keyboard) {
    await page.keyboard.press("Control+A");
    await page.keyboard.press("Delete");
    await page.keyboard.insertText(text);
  } else {
    await b.evaluate((el, t) => { el.focus(); document.execCommand("selectAll", false); document.execCommand("insertText", false, t); }, text);
  }
  await page.waitForTimeout(600);
  return await b.evaluate((el) => (el.tagName === "TEXTAREA" ? el.value : el.innerText));
}

export async function clickSend(page, { send, actionTimeout }) {
  const btn = page.locator(send).first();
  if (await btn.count()) {
    if (await btn.isDisabled()) return { sent: false, reason: "the send button is disabled" };
    try { await btn.click({ timeout: actionTimeout }); } catch { await btn.evaluate((el) => el.click()); }
    return { sent: true, via: "button" };
  }
  await page.keyboard.press("Enter");
  return { sent: true, via: "enter" };
}

export async function imageState(page, { image, stop, minPx, turn }) {
  return await page.evaluate(({ image, stop, minPx, turn }) => {
    const seen = new Set();
    const imgs = [];
    for (const i of document.querySelectorAll(image)) {
      const src = i.currentSrc || i.src;
      if (!src || seen.has(src) || !i.complete || (i.naturalWidth || 0) < minPx) continue;
      seen.add(src);
      imgs.push({ src, w: i.naturalWidth, h: i.naturalHeight });
    }
    const turns = document.querySelectorAll(turn || '[data-message-author-role="assistant"]');
    const last = turns[turns.length - 1];
    return { imgs, busy: !!document.querySelector(stop), url: location.href, text: last ? last.innerText.slice(0, 400) : "" };
  }, { image, stop, minPx, turn });
}

// Reads the picture inside the page (same origin, with the page's own login) into a base64 string kept on window,
// so it can be taken out in pieces; falls back to drawing it on a canvas.
export async function stash(page, { src }) {
  return await page.evaluate(async (src) => {
    const toB64 = (blob) => new Promise((res, rej) => {
      const fr = new FileReader(); fr.onload = () => res(String(fr.result).split(",")[1] || ""); fr.onerror = rej; fr.readAsDataURL(blob);
    });
    try {
      const r = await fetch(src, { credentials: "include" });
      if (r.ok) {
        const blob = await r.blob();
        if (blob.type.startsWith("image/")) {
          window.__cfImage = await toB64(blob);
          return { ok: true, how: "fetched", type: blob.type, length: window.__cfImage.length };
        }
      }
    } catch { /* cross-origin without CORS: try the canvas */ }
    try {
      const img = [...document.images].find((i) => (i.currentSrc || i.src) === src);
      if (!img) return { ok: false, error: "the image left the page" };
      const cv = document.createElement("canvas");
      cv.width = img.naturalWidth; cv.height = img.naturalHeight;
      cv.getContext("2d").drawImage(img, 0, 0);
      window.__cfImage = cv.toDataURL("image/png").split(",")[1];
      return { ok: true, how: "canvas", type: "image/png", length: window.__cfImage.length };
    } catch (e) { return { ok: false, error: String(e).slice(0, 200) }; }
  }, src);
}

export async function chunk(page, { from, size }) {
  return await page.evaluate(({ from, size }) => (window.__cfImage || "").slice(from, from + size), { from, size });
}

export async function unstash(page) {
  await page.evaluate(() => { delete window.__cfImage; });
  return true;
}

// Last resort: a screenshot of the picture as shown (display size, not the original resolution).
export async function shot(page, { src, file }) {
  await page.evaluate((src) => {
    const img = [...document.images].find((i) => (i.currentSrc || i.src) === src);
    if (img) img.setAttribute("data-cf-pick", "1");
  }, src);
  await page.locator('img[data-cf-pick="1"]').first().screenshot({ path: file });
  return true;
}

// --- the task ---

export async function generate(session, cfg, args, log) {
  return imageChat(session, cfg, cfg.images?.providers?.chrome || {}, args, log, { name: "ChatGPT", prefix: "chatgpt", url: "https://chatgpt.com/" });
}

// The steps every image chat in the owner's browser shares (ChatGPT here, Gemini in gemini_image.mjs): open a new chat,
// type the prompt and check it, send, wait for a finished picture that stays put, then save the largest one.
export async function imageChat(session, cfg, pc, { prompt, out_dir }, log, { name, prefix, url }) {
  const sel = pc.selectors || {};
  if (!prompt || !prompt.trim()) throw new Error("no prompt");
  if (!out_dir || !path.isAbsolute(out_dir) || !fs.existsSync(out_dir)) throw new Error("Studio did not give a folder for the image");
  const b = cfg.browser;
  const text = prompt.replace(/\s*\n+\s*/g, " ").trim();  // Enter would send early; one line is safer

  const opened = await session.run(openChat, [{ url: pc.url || url, timeout: b.navigation_timeout_ms,
    waitUntil: b.wait_until, box: sel.box }]);
  if (!opened.ready) throw new Error(`${name}'s prompt box did not appear (${opened.url}). Log in to ${name} in this Chrome, then try again.`);
  await warnIfHidden(session, log);

  let typed = await session.run(typePrompt, [{ box: sel.box, text, keyboard: false, actionTimeout: b.action_timeout_ms }]);
  if (norm(typed) !== norm(text)) {
    log("prompt not typed exactly; typing it again with the keyboard");
    typed = await session.run(typePrompt, [{ box: sel.box, text, keyboard: true, actionTimeout: b.action_timeout_ms }]);
  }
  if (norm(typed) !== norm(text)) throw new Error(`could not type the prompt into ${name} exactly; nothing was sent`);
  const sent = await session.run(clickSend, [{ send: sel.send, actionTimeout: b.action_timeout_ms }], { idempotent: false });
  if (!sent.sent) throw new Error(`could not send the prompt: ${sent.reason}`);
  log("prompt sent; waiting for the image");

  const deadline = Date.now() + (pc.wait_seconds || 240) * 1000;
  const need = pc.stable_polls || 3;
  let last = "", same = 0, state = null, quiet = 0;
  while (Date.now() < deadline) {
    await sleep(pc.poll_ms || 3000);
    state = await session.run(imageState, [{ image: sel.image, stop: sel.stop, minPx: pc.min_px || 256, turn: sel.turn }]);
    const key = state.imgs.map((i) => i.src).join("|");
    if (state.imgs.length && !state.busy) {
      same = key === last ? same + 1 : 1;
      if (same >= need) break;
    } else same = 0;
    last = key;
    // An answer in words only (a refusal or a question back) that stays put.
    quiet = !state.busy && !state.imgs.length && state.text ? quiet + 1 : 0;
    if (quiet >= need + 2) throw new Error(`${name} answered without an image: ${state.text.slice(0, 300)}`);
  }
  if (!state || !state.imgs.length || same < need) throw new Error(`no finished image after ${pc.wait_seconds || 240} s; the chat is still open in the Farocast tab group`);

  const pick = state.imgs.reduce((a, x) => (x.w * x.h > a.w * a.h ? x : a));  // the full picture, not a preview
  const base = path.join(out_dir, `${prefix}-${Date.now()}`);
  let file, how;
  const s = await session.run(stash, [{ src: pick.src }]);
  if (s.ok) {
    const size = pc.chunk_chars || 400000;
    let b64 = "";
    for (let from = 0; from < s.length; from += size) b64 += await session.run(chunk, [{ from, size }]);
    await session.run(unstash, []).catch(() => {});
    if (b64.length !== s.length) throw new Error("the image arrived incomplete; try again");
    file = base + (EXT[s.type] || ".png");
    fs.writeFileSync(file, Buffer.from(b64, "base64"));
    how = s.how;
  } else {
    log(`could not read the image directly (${s.error}); saving a screenshot of it instead`);
    file = base + ".png";
    await session.run(shot, [{ src: pick.src, file }]);
    how = "screenshot";
  }
  log(`image saved (${how}, ${pick.w}x${pick.h})`);
  return { files: [{ path: file, how, width: pick.w, height: pick.h }], chat_url: state.url };
}
