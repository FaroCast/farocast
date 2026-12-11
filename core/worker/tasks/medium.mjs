// Medium: numbers for your own stories, from each story's stats page (medium.com/me/stats/post/<id>), read in the
// owner's logged-in Chrome. The page shows each number just before its label ("103 Presentations", "16 Views").
async function readStats(page, { url, timeout, waitUntil, before }) {
  await page.goto(url, { timeout, waitUntil });
  // wait for the reach funnel, not a fixed time: the numbers arrive after the page shell
  const first = Object.values(before)[0];
  await page.getByText(first, { exact: true }).first().waitFor({ state: "attached", timeout: 15000 }).catch(() => {});
  // the stats page has no <main>; the body's text holds the funnel
  const parts = (await page.locator("body").innerText()).split(/\n+/).map((s) => s.trim()).filter(Boolean);
  const num = (s) => { const m = /^([\d.,]+)\s*([KkMm]?)$/.exec(s || ""); if (!m) return null;
    return Math.round(parseFloat(m[1].replace(/,/g, "")) * ({ k: 1e3, m: 1e6 }[m[2].toLowerCase()] || 1)); };
  const out = {};
  parts.forEach((p, i) => { for (const [k, label] of Object.entries(before)) if (p === label && out[k] == null) out[k] = num(parts[i - 1]); });
  const denied = /you don.t have access to this page/i.test(parts.join(" "));
  return { ...out, signed_in: !denied && (!/sign in|get started/i.test(parts.slice(0, 15).join(" ")) || Object.keys(out).length > 0), denied };
}

// Claps and responses are public: the story page's own data (window.__APOLLO_STATE__, "Post:<id>") holds them, so
// they are read whichever Medium account is signed in. Medium shows no number at all when there are none.
async function readPublic(page, { url, id, timeout, waitUntil }) {
  await page.goto(url, { timeout, waitUntil });
  await page.waitForFunction((k) => !!(window.__APOLLO_STATE__ && window.__APOLLO_STATE__[k]), `Post:${id}`, { timeout: 15000 }).catch(() => {});
  return await page.evaluate((k) => {
    const v = (window.__APOLLO_STATE__ || {})[k];
    if (!v) return {};
    return { reactions: typeof v.clapCount === "number" ? v.clapCount : null, comments: v.postResponses?.count ?? null };
  }, `Post:${id}`);
}

export async function metrics(session, cfg, { urls }, log) {
  const m = cfg.metrics || {};
  const tpl = m.medium_stats_url || "https://medium.com/me/stats/post/{id}";
  const out = {};
  for (const u of urls) {
    // a story link ends with its id: .../before-ai-builds-the-graph-give-it-the-shape-c8021af6894f
    const id = (u.split(/[?#]/)[0].replace(/\/$/, "").match(/[-/]([0-9a-f]{8,16})$/) || [])[1];
    if (!id) { out[u] = { error: "no story id in this link" }; continue; }
    const nav = { timeout: cfg.browser.navigation_timeout_ms, waitUntil: cfg.browser.wait_until };
    let pub = {}, stats = {}, why = null;
    try { pub = await session.run(readPublic, [{ url: u, id, ...nav }]); }
    catch (e) { why = String(e.message || e).split("\n")[0]; }
    try {
      const r = await session.run(readStats, [{ url: tpl.replace("{id}", id), ...nav,
        before: m.medium_before || { impressions: "Presentations", views: "Views", reads: "Reads" } }]);
      const { signed_in, denied, ...nums } = r;
      stats = nums;
      if (!Object.keys(nums).length) why = denied ? "Medium is signed in to another account in this Chrome: sign in as the author to read views and reads"
        : signed_in ? "the stats page showed no numbers (is it your story?)" : "not signed in to Medium in this Chrome";
    } catch (e) { why = String(e.message || e).split("\n")[0]; }
    const nums = Object.fromEntries(Object.entries({ ...pub, ...stats }).filter(([, v]) => v != null));
    // claps alone are worth keeping; the note says why views are missing
    out[u] = Object.keys(nums).length ? { ...nums, ...(why ? { note: why } : {}) } : { error: why || "no numbers on either page" };
    log(`${id}: ${JSON.stringify(out[u])}`);
    await new Promise((r) => setTimeout(r, m.pause_ms || 1500));
  }
  return { metrics: out };
}
