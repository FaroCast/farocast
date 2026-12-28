// What a form task may and may not do, as plain functions (no browser), so tests/forms_task.test.mjs can check them.
// tasks/forms.mjs asks these before every field and every click:
//  * finalPress: a button that sends, publishes, pays, joins, saves or accepts is never pressed; it is left for the owner.
//  * secretField: passwords, one-time codes, card and bank numbers, keys and terms boxes are never filled or ticked.
//  * secretValue: a value that looks like a card number, an IBAN or a key stops the whole task before any page opens.
// The lists err on the side of leaving a step to the owner: a refused step costs one click, a wrong one cannot be undone.

const FINAL = /\b(submit|publish|post|send|pay|buy|purchase|order|checkout|check out|join|subscribe|donate|pledge|accept|agree|confirm|save|create|register|sign ?up|sign ?in|log ?in|launch|go live|schedule|upload|apply|finish|complete|delete|remove|verify)\b/i;
const NEXT = /^(next|continue)$/i;

/** True when pressing this element would finish, send or accept something. desc: {text, type, tag} as the page shows it. */
export function finalPress(desc) {
  const text = String(desc?.text || "").replace(/\s+/g, " ").trim();
  if (FINAL.test(text)) return true;
  if (String(desc?.type || "").toLowerCase() === "submit") return !NEXT.test(text);  // a submit button may only be "Next"
  return false;
}

const SECRET_NAME = /pass(word|code|phrase)?\b|\bpin\b|\botp\b|one[- ]?time|verification code|security code|auth(entication)? code|\b2fa\b|\bmfa\b|\bcvc\b|\bcvv\b|card ?number|credit card|\biban\b|\bswift\b|\bbic\b|routing|account number|\bbank|api[ _-]?key|secret|token|private key/i;
const TERMS = /terms|agree|accept|consent|conditions|policy/i;

/** Why this field is never filled by a task, or null when it may be. desc: what the page says about the element. */
export function secretField(desc) {
  const type = String(desc?.type || "").toLowerCase();
  if (type === "password") return "password field";
  if (/one-time-code|cc-|password/i.test(desc?.autocomplete || "")) return `field marked ${desc.autocomplete}`;
  const words = [desc?.label, desc?.name, desc?.id, desc?.aria, desc?.placeholder].filter(Boolean).join(" ");
  if (SECRET_NAME.test(words)) return `field "${words.slice(0, 60)}" asks for a secret`;
  if ((type === "checkbox" || type === "radio") && TERMS.test(words)) return "terms or consent box (the owner ticks it)";
  return null;
}

function luhn(d) {
  let sum = 0;
  for (let i = 0; i < d.length; i++) {
    let n = Number(d[d.length - 1 - i]);
    if (i % 2) { n *= 2; if (n > 9) n -= 9; }
    sum += n;
  }
  return sum % 10 === 0;
}

/** Why this value must never be typed by a task, or null. */
export function secretValue(value) {
  const v = String(value ?? "").trim();
  const digits = v.replace(/[\s-]/g, "");
  if (/^\d{13,19}$/.test(digits) && luhn(digits)) return "looks like a card number";
  if (/^[A-Z]{2}\d{2}[A-Z0-9]{11,30}$/.test(v.replace(/\s/g, ""))) return "looks like an IBAN";
  if (/^(sk|pk|rk)[-_]|^gh[pousr]_|^github_pat_|^xox[abpr]-|^AKIA[0-9A-Z]{12}|^AIza|^hf_|^glpat-|^ya29\./.test(v)) return "looks like an API key or token";
  if (/^[A-Za-z0-9_\-+/=]{32,}$/.test(v) && /\d/.test(v) && /[A-Za-z]/.test(v)) return "looks like a key or token";
  return null;
}

/** Put values into {{name}} placeholders. Returns the text and the names that had no value. */
export function fillIn(text, values) {
  const missing = [];
  const out = String(text ?? "").replace(/\{\{\s*([\w.-]+)\s*\}\}/g, (m, k) => {
    const v = values?.[k];
    if (v === undefined || v === null || v === "") { missing.push(k); return m; }
    return String(v);
  });
  return { text: out, missing };
}

/** Check a task's steps before any page opens: shape, placeholders and secret values. Throws on a secret value or a
 *  bad step; returns {steps, skipped} where skipped are fields whose placeholder has no value yet. */
export function planSteps(steps, values) {
  if (!Array.isArray(steps)) throw new Error("fields must be a list of {label | selector, value} or {click}");
  const out = [], skipped = [];
  steps.forEach((s, i) => {
    const where = s?.label || s?.selector || s?.click;
    if (!where) throw new Error(`step ${i + 1} has no label, selector or click`);
    if (s.click !== undefined) { out.push({ i, click: String(s.click), selector: s.selector || null }); return; }
    if (s.value === undefined) throw new Error(`step ${i + 1} (${where}) has no value`);
    const v = typeof s.value === "string" ? fillIn(s.value, values) : { text: s.value, missing: [] };
    if (v.missing.length) { skipped.push({ step: i + 1, field: where, reason: `needs a value for ${v.missing.join(", ")}` }); return; }
    const bad = typeof v.text === "string" && secretValue(v.text);
    if (bad) throw new Error(`step ${i + 1} (${where}): the value ${bad}; tasks never type secrets. Nothing was opened`);
    out.push({ i, label: s.label || null, selector: s.selector || null, exact: !!s.exact, value: v.text });
  });
  return { steps: out, skipped };
}
