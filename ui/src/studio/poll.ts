// Polling that rests while the Studio tab is hidden (another tab in front, the window minimised): the API, and through
// it the browser worker, is not asked every few seconds for a page nobody sees. Coming back to the tab reads at once.

/** Call `fn` every `ms` while the page is visible, and once more when it becomes visible again. Returns a stop function. */
export function everyWhileVisible(fn: () => void, ms: number): () => void {
  const tick = () => { if (document.visibilityState === "visible") fn(); };
  const t = setInterval(tick, ms);
  const onShow = () => { if (document.visibilityState === "visible") fn(); };
  document.addEventListener("visibilitychange", onShow);
  return () => { clearInterval(t); document.removeEventListener("visibilitychange", onShow); };
}
