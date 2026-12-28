// Web forms in the owner's own Chrome: fill a whole form and leave only the final press to the owner.
//
// Each form opens in a NEW tab of the Farocast tab group. When it is filled, the worker goes back to its own tab, so
// the form tab stays open, untouched by later tasks, for the owner to check and press the last button.
//
// Steps (fields): {label | selector, value, exact?} fills a box, picks a <select> option by its text, or ticks
// (true) / clears (false) a checkbox; {click: "Next", selector?} presses a button that only moves within the form.
// {{name}} in a value or URL comes from args.values, then cfg.forms.values; a field still missing a value is skipped
// and reported. What is never done (tasks/form_rules.mjs): pressing a button that sends, publishes, pays, joins,
// saves or accepts; ticking a terms box; filling a password, code, card, bank, key or token field; typing a value
// that looks like a card number, IBAN or key (that stops the task before any page opens).
//
// Tasks:
//   fill       {url, fields[], values?, shots?, template_only?}       one form; screenshot as proof
//   open_pages {pages: [{url, fields?[]}], values?, shots?}           sign-up and key pages left open for the owner
// Both return what was filled, what was refused or skipped and why, the final buttons left for the owner, and the
// screenshot paths. Nothing is ever submitted.
import fs from "node:fs";
import path from "node:path";
import { cfHome } from "../config.mjs";
import { finalPress, secretField, fillIn, planSteps } from "./form_rules.mjs";

// One step in the page: find the element, describe it, and (act) fill or click it. Serialised to the page side, so
// it uses only its arguments. The password and code check here is a second lock behind form_rules.mjs.
async function pageStep(page, s, act) {
  let loc;
  if (s.click !== undefined) {
    loc = s.selector ? page.locator(s.selector) : page.getByRole("button", { name: s.click, exact: true });
    if (!s.selector && !(await loc.count())) loc = page.getByRole("link", { name: s.click, exact: true });
  } else {
    loc = s.selector ? page.locator(s.selector) : page.getByLabel(s.label, { exact: !!s.exact });
    if (!s.selector && !(await loc.count())) loc = page.getByPlaceholder(s.label, { exact: !!s.exact });
  }
  const count = await loc.count();
  if (!count) return { found: false };
  const el = loc.first();
  const d = await el.evaluate((e) => ({
    tag: e.tagName.toLowerCase(),
    // A <button> outside a form submits nothing, whatever its default type says.
    type: (e.getAttribute("type") || (e.tagName === "BUTTON" ? (e.form ? "submit" : "button") : e.type || "")).toLowerCase(),
    name: e.getAttribute("name") || "", id: e.id || "", autocomplete: e.getAttribute("autocomplete") || "",
    aria: e.getAttribute("aria-label") || "", placeholder: e.getAttribute("placeholder") || "",
    text: (e.innerText || e.value || e.getAttribute("aria-label") || "").trim().slice(0, 80),
    label: [...(e.labels || [])].map((l) => l.innerText.trim()).join(" ").slice(0, 120), editable: e.isContentEditable }));
  if (!act) return { found: true, count, ...d };
  if (d.type === "password" || /one-time-code|cc-|password/i.test(d.autocomplete)) return { found: true, done: false, error: "secret field" };
  if (s.click !== undefined) { await el.click({ timeout: 10000 }); return { found: true, done: true }; }
  if (d.tag === "select") {
    await el.selectOption({ label: String(s.value) }).catch(() => el.selectOption(String(s.value)));
    return { found: true, done: true, got: await el.evaluate((e) => e.options[e.selectedIndex]?.text || e.value) };
  }
  if (d.type === "checkbox" || d.type === "radio") {
    if (s.value === true || s.value === "true") await el.check(); else await el.uncheck();
    return { found: true, done: true, got: await el.isChecked() };
  }
  await el.fill(String(s.value));
  return { found: true, done: true, got: d.editable ? await el.innerText() : await el.inputValue() };
}

async function visibleButtons(page) {
  return page.evaluate(() => [...document.querySelectorAll('button, input[type="submit"], input[type="button"], [role="button"]')]
    .filter((e) => e.offsetWidth || e.offsetHeight || e.getClientRects().length)
    .map((e) => ({ text: (e.innerText || e.value || e.getAttribute("aria-label") || "").trim().slice(0, 60),
      type: (e.getAttribute("type") || (e.tagName === "BUTTON" ? (e.form ? "submit" : "button") : e.type || "")).toLowerCase() }))
    .filter((b) => b.text).slice(0, 80));
}

const stamp = () => new Date().toISOString().replace(/[:.]/g, "-").slice(0, 19);
const sameText = (a, b) => String(a ?? "").replace(/\s+/g, " ").trim() === String(b ?? "").replace(/\s+/g, " ").trim();

async function currentTab(session) {
  const t = await session.call("browser_tabs", { action: "list" });
  const m = /^- (\d+): \(current\)/m.exec(t || "");
  return m ? Number(m[1]) : null;
}

// Fill one page in a tab of its own; returns the report. The tab is left open.
async function fillPage(session, cfg, { url, fields = [], values, shot }, log) {
  const plan = planSteps(fields, values);                       // throws on a secret value, before anything opens
  const u = fillIn(url, values);
  if (u.missing.length) throw new Error(`the address needs a value for ${u.missing.join(", ")}. Nothing was opened`);
  if (!/^https:\/\//.test(u.text)) throw new Error(`only https addresses are opened, not ${u.text}`);
  const back = await currentTab(session);
  await session.call("browser_tabs", { action: "new", url: u.text }, cfg.browser.navigation_timeout_ms + 30000);
  log(`opened ${u.text} in a new tab`);
  const filled = [], refused = [], missing = [], skipped = plan.skipped;
  try {
    for (const s of plan.steps) {
      const where = s.label || s.selector || s.click;
      const d = await session.run(pageStep, [s, false], { timeoutMs: 30000 });
      if (!d?.found) { missing.push({ step: s.i + 1, field: where }); log(`not found on the page: ${where}`); continue; }
      if (s.click !== undefined) {
        if (finalPress(d)) {
          refused.push({ step: s.i + 1, field: where, reason: `"${d.text || where}" would finish the form; left for you` });
          log(`stopped before "${d.text || where}": the owner presses it`);
          break;                                                 // later steps assume the press happened
        }
      } else {
        const why = secretField(d);
        if (why) { refused.push({ step: s.i + 1, field: where, reason: why }); log(`left empty: ${where} (${why})`); continue; }
      }
      const r = await session.run(pageStep, [s, true], { timeoutMs: 30000, idempotent: s.click === undefined });
      if (!r?.done) { refused.push({ step: s.i + 1, field: where, reason: r?.error || "not done" }); continue; }
      if (s.click !== undefined) { filled.push({ step: s.i + 1, clicked: where }); log(`pressed ${where}`); continue; }
      const ok = typeof s.value === "boolean" ? r.got === s.value : sameText(r.got, s.value);
      filled.push({ step: s.i + 1, field: where, ok });
      log(ok ? `filled ${where}` : `filled ${where}, but the box reads back differently`);
    }
    const buttons = (await session.run(visibleButtons, [], { timeoutMs: 30000 })) || [];
    const final_buttons = [...new Set(buttons.filter(finalPress).map((b) => b.text))];
    fs.mkdirSync(path.dirname(shot), { recursive: true });
    await session.runOnce(async (page, p) => { await page.screenshot({ path: p, fullPage: true }); return p; }, [shot], 30000);
    log(`screenshot ${shot}`);
    return { url: u.text, filled, refused, skipped, missing, final_buttons, screenshot: shot, waits_on_you: true };
  } finally {
    // Back to the worker's own tab, so the next task never touches the form. With no tab of its own, open a blank one.
    if (back === null) await session.call("browser_tabs", { action: "new", url: "about:blank" }).catch(() => {});
    else await session.call("browser_tabs", { action: "select", index: back }).catch(() => {});
  }
}

const valuesOf = (cfg, args) => ({ ...((cfg.forms || {}).values || {}), ...(args.values || {}) });
const shotsDir = (args) => args.shots || path.join(cfHome(), "runs", "forms", stamp());

export async function fill(session, cfg, args, log) {
  if (args.template_only) throw new Error("this form task is a template only; copy it and remove template_only to run it");
  if (!args.url) throw new Error("url is required");
  const r = await fillPage(session, cfg, { url: args.url, fields: args.fields, values: valuesOf(cfg, args),
    shot: path.join(shotsDir(args), "form.png") }, log);
  return { ok: true, ...r, note: `filled; the tab is open for you${r.final_buttons.length ? `, press ${r.final_buttons.join(" or ")} yourself` : ""}` };
}

export async function open_pages(session, cfg, args, log) {
  if (args.template_only) throw new Error("this form task is a template only; copy it and remove template_only to run it");
  if (!Array.isArray(args.pages) || !args.pages.length) throw new Error("pages is required: [{url, fields?}]");
  const values = valuesOf(cfg, args), dir = shotsDir(args);
  args.pages.forEach((p) => planSteps(p.fields || [], values));  // every secret check first, before any tab opens
  const pages = [];
  for (const [n, p] of args.pages.entries()) {
    try { pages.push({ ok: true, ...(await fillPage(session, cfg, { url: p.url, fields: p.fields || [], values, shot: path.join(dir, `page-${n + 1}.png`) }, log)) }); }
    catch (e) { pages.push({ ok: false, url: p.url, error: String(e.message || e).split("\n")[0].slice(0, 300) }); log(`page ${n + 1} failed: ${e.message.split("\n")[0]}`); }
  }
  return { ok: pages.every((p) => p.ok), pages, waiting_on_you: pages.filter((p) => p.ok).map((p) => p.url) };
}
