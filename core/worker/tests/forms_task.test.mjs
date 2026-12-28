// Offline tests for the form tasks (tasks/forms.mjs, tasks/form_rules.mjs): fill a whole form, never press the final
// button, never fill a secret field, never type a secret value. A headless Chromium loads a stand-in form served from
// memory (no network); the session runs each page function from its source text, as the worker does, and stands in for
// the tab calls. Run from core/worker: node --test tests/forms_task.test.mjs
import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { chromium } from "playwright";
import { fill, open_pages } from "../tasks/forms.mjs";
import { finalPress, secretField, secretValue, planSteps } from "../tasks/form_rules.mjs";

const FORM = `<!doctype html><title>Form</title><form id="f" onsubmit="window.submitted = true; return false">
  <label>Name <input name="n"></label>
  <label>Public email <input name="e" type="email"></label>
  <label>Website <input name="w"></label>
  <label>Password <input name="p" type="password"></label>
  <label>Code <input name="c" autocomplete="one-time-code"></label>
  <label>Country <select name="k"><option>Pakistan</option><option>Spain</option></select></label>
  <label><input type="checkbox" name="t"> I agree to the terms</label>
  <button type="button" onclick="document.getElementById('more').hidden = false">Next</button>
  <div id="more" hidden><label>Description <textarea name="d"></textarea></label><label>After <input name="a"></label></div>
  <button type="submit" onclick="window.saved = true">Save</button>
</form>`;

const cfg = { browser: { navigation_timeout_ms: 5000 }, forms: { values: { name: "Example Name" } } };

async function withSession(body) {
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage();
    await page.route("**/*", (route) => route.request().url().startsWith("https://forms.test/")
      ? route.fulfill({ contentType: "text/html", body: FORM }) : route.fulfill({ status: 404, body: "not here" }));
    const calls = [];
    const exec = async (fn, args) => new Function(`return (${fn.toString()})`)()(page, ...args);
    const session = {
      calls, page,
      run: (fn, args = []) => exec(fn, args), runOnce: (fn, args = []) => exec(fn, args),
      call: async (name, a) => {
        calls.push(`${a.action}${a.index !== undefined ? ":" + a.index : ""}`);
        if (a.action === "list") return "- 0: (current) [Farocast](about:blank)";
        if (a.action === "new") await page.goto(a.url);
        return "ok";
      },
    };
    return await body(session);
  } finally { await browser.close(); }
}

const tmp = () => fs.mkdtempSync(path.join(os.tmpdir(), "faro-forms-"));

test("fill fills every allowed field, refuses secrets and stops before Save", async () => {
  await withSession(async (s) => {
    const shots = tmp();
    const r = await fill(s, cfg, { url: "https://forms.test/new", shots, values: { public_email: "inbox@example.org" }, fields: [
      { label: "Name", value: "{{name}}" },
      { label: "Public email", value: "{{public_email}}" },
      { label: "Website", value: "{{website}}" },
      { label: "Password", value: "hunter2" },
      { label: "Code", value: "123456" },
      { label: "I agree to the terms", value: true },
      { label: "Country", value: "Spain" },
      { click: "Next" },
      { label: "Description", value: "Short text" },
      { click: "Save" },
      { label: "After", value: "never typed" },
    ] }, () => {});
    const v = await s.page.evaluate(() => Object.fromEntries(new FormData(document.getElementById("f"))));
    assert.equal(v.n, "Example Name");
    assert.equal(v.e, "inbox@example.org");
    assert.equal(v.p, "");
    assert.equal(v.c, "");
    assert.equal(v.t, undefined);               // terms box left unticked
    assert.equal(v.k, "Spain");
    assert.equal(v.d, "Short text");
    assert.equal(v.a, "");                      // nothing after the final press
    assert.equal(await s.page.evaluate(() => !!(window.saved || window.submitted)), false);
    assert.deepEqual(r.skipped.map((x) => x.field), ["Website"]);
    assert.deepEqual(r.refused.map((x) => x.field), ["Password", "Code", "I agree to the terms", "Save"]);
    assert.ok(r.final_buttons.includes("Save"));
    assert.ok(fs.statSync(r.screenshot).size > 0);
    assert.deepEqual(s.calls, ["list", "new", "select:0"]);  // back to the worker's tab; the form tab stays open
  });
});

test("a secret value stops the task before any tab opens", async () => {
  await withSession(async (s) => {
    for (const value of ["4111 1111 1111 1111", "sk-abc123def456", "DE89370400440532013000"]) {
      await assert.rejects(fill(s, cfg, { url: "https://forms.test/", fields: [{ label: "Name", value }] }, () => {}), /never type secrets/);
    }
    assert.deepEqual(s.calls, []);
  });
});

test("a template-only task and a plain http address never open", async () => {
  await withSession(async (s) => {
    await assert.rejects(fill(s, cfg, { url: "https://forms.test/", fields: [], template_only: true }, () => {}), /template only/);
    await assert.rejects(fill(s, cfg, { url: "http://forms.test/", fields: [] }, () => {}), /only https/);
    assert.deepEqual(s.calls, []);
  });
});

test("open_pages leaves each page open and says which wait on the owner", async () => {
  await withSession(async (s) => {
    const r = await open_pages(s, cfg, { shots: tmp(), pages: [
      { url: "https://forms.test/signup", fields: [{ label: "Name", value: "{{name}}" }] },
      { url: "https://forms.test/{{missing}}" },
    ] }, () => {});
    assert.equal(r.ok, false);
    assert.deepEqual(r.waiting_on_you, ["https://forms.test/signup"]);
    assert.match(r.pages[1].error, /needs a value for missing/);
    assert.deepEqual(s.calls, ["list", "new", "select:0"]);
  });
});

test("final-press rules", () => {
  for (const text of ["Submit", "Publish", "Save", "Pay now", "Join for free", "Create app", "Sign up", "I accept", "Place order"])
    assert.equal(finalPress({ text, type: "button" }), true, text);
  for (const text of ["Next", "Continue", "Add position", "Show more"]) assert.equal(finalPress({ text, type: "button" }), false, text);
  assert.equal(finalPress({ text: "Next", type: "submit" }), false);
  assert.equal(finalPress({ text: "Go", type: "submit" }), true);
});

test("secret fields and values", () => {
  assert.ok(secretField({ type: "password" }));
  assert.ok(secretField({ autocomplete: "cc-number" }));
  for (const label of ["API key", "Client secret", "Verification code", "IBAN", "Card number", "Access token"]) assert.ok(secretField({ type: "text", label }), label);
  assert.ok(secretField({ type: "checkbox", label: "I agree to the Terms of Service" }));
  for (const label of ["Name", "Website", "Email", "Description", "App name"]) assert.equal(secretField({ type: "text", label }), null, label);
  for (const v of ["4111111111111111", "ghp_abcdefghijklmnopqrstuvwxyz0123456789", "AIzaSyA1234567890abcdefghijklmnopqrstu"]) assert.ok(secretValue(v), v);
  for (const v of ["https://example.org/a/very/long/path/that/goes/on/and/on/1234", "inbox@example.org", "2026", "Open-source AI engineer"])
    assert.equal(secretValue(v), null, v);
  assert.throws(() => planSteps([{ label: "Name" }], {}), /no value/);
});
