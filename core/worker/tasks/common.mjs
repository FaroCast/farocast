// Helpers shared by platform tasks: text normalisation, verified typing with retries.
export const ZW = /[​-‍⁠﻿]/g;
export function norm(s) {
  return (s || "").normalize("NFC").replace(ZW, "").replace(/ /g, " ").replace(/[ \t]+\n/g, "\n")
    .replace(/\n{3,}/g, "\n\n").trim();
}

// First point where the two texts differ, for a readable "stray characters" report.
export function diffAt(want, got) {
  const a = norm(want), b = norm(got);
  let i = 0;
  while (i < a.length && a[i] === b[i]) i++;
  return { index: i, expected: a.slice(Math.max(0, i - 15), i + 25), typed: b.slice(Math.max(0, i - 15), i + 25) };
}

// Type `text` with `fill` (a page function returning what the box now holds), compare, clear and retype on a
// mismatch. Returns {ok, attempts, typed}. Never publishes anything.
export async function typeVerified(session, fill, args, text, attempts, log) {
  let typed = "";
  for (let k = 1; k <= attempts; k++) {
    typed = await session.run(fill, args);
    if (norm(typed) === norm(text)) return { ok: true, attempts: k, typed };
    const d = diffAt(text, typed);
    log(`typed text differs on attempt ${k} at character ${d.index}: expected "${d.expected}", box has "${d.typed}"; retyping`);
  }
  return { ok: false, attempts, typed, diff: diffAt(text, typed) };
}

// Chrome pauses a tab that is not the active tab of its window; sites then stop drawing and checks stall.
// The worker brings its tab to the front, but another tab in the same window can take it back at any moment.
export async function warnIfHidden(session, log) {
  try {
    const v = await session.runOnce(async (page) => page.evaluate(() => document.visibilityState), [], 15000);
    if (v !== "visible") log("the Farocast tab is behind another tab, so Chrome slows it down. Move the Farocast tab group into its own Chrome window to keep it steady.");
  } catch { /* the step itself will report a real problem */ }
}
