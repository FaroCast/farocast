// Lists of what is live on each platform, read from the pages you see when logged in. Studio matches them to the
// files in your content folder (core/studio_api/sync.py) so the record shows what really went out.

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

// Scroll a page, calling `collect` each round, until nothing new turns up for `idle` rounds or `max` rounds pass.
async function scrollCollect(page, { url, timeout, waitUntil, ready, max, idle, pause, more, collect }) {
  await page.goto(url, { timeout, waitUntil });
  if (ready) { try { await page.locator(ready).first().waitFor({ state: "attached", timeout }); } catch { /* empty list */ } }
  await page.waitForTimeout(pause);
  const seen = new Map();
  let still = 0;
  for (let i = 0; i < max && still < idle; i++) {
    const got = (await page.evaluate(collect)) || [];
    const before = seen.size;
    for (const r of got) if (r && r.url && !seen.has(r.url)) seen.set(r.url, r);
    still = seen.size === before ? still + 1 : 0;
    // Pages scroll the window or an inner element (LinkedIn scrolls <main>); move every scroller to its end, then
    // click the list's own "show more" button when there is one (it works even when the tab is in the background).
    await page.evaluate((more) => {
      window.scrollTo(0, document.body.scrollHeight);
      for (const e of document.querySelectorAll("main, [role=main], div")) {
        if (e.scrollHeight > e.clientHeight + 200 && /auto|scroll/.test(getComputedStyle(e).overflowY)) {
          e.scrollTop = e.scrollHeight; e.dispatchEvent(new Event("scroll"));
        }
      }
      if (more) { const b = [...document.querySelectorAll("button")].find((x) => new RegExp(more, "i").test(x.innerText.trim())); if (b) b.click(); }
    }, more || "");
    await page.waitForTimeout(pause);
  }
  return [...seen.values()];
}

function base(cfg) {
  const s = cfg.sync || {};
  return { timeout: cfg.browser.navigation_timeout_ms, waitUntil: cfg.browser.wait_until,
    max: s.max_scrolls || 40, idle: s.idle_scrolls || 3, pause: s.pause_ms || 1500 };
}

async function mediumStories(page, { url, timeout, waitUntil, handle, endpoint, pageSize, maxPages }) {
  await page.goto(url, { timeout, waitUntil });
  return await page.evaluate(async ({ handle, endpoint, pageSize, maxPages }) => {
    const out = [];
    let from = null;
    for (let i = 0; i < maxPages; i++) {
      const paging = from ? `{limit:${pageSize}, from:"${from}"}` : `{limit:${pageSize}}`;
      const q = `query{userResult(username:"${handle}"){... on User{homepagePostsConnection(paging:${paging}){posts{title mediumUrl firstPublishedAt} pagingInfo{next{from limit}}}}}}`;
      const r = await fetch(endpoint, { method: "POST", headers: { "content-type": "application/json", accept: "application/json" }, body: JSON.stringify({ query: q }) });
      const j = await r.json();
      const c = j?.data?.userResult?.homepagePostsConnection;
      if (!c) throw new Error("Medium answered without a story list: " + JSON.stringify(j.errors || j).slice(0, 200));
      for (const p of c.posts) out.push({ url: p.mediumUrl.split("?")[0], title: p.title, time: p.firstPublishedAt ? new Date(p.firstPublishedAt).toISOString() : null });
      from = c.pagingInfo?.next?.from;
      if (!from || !c.posts.length) break;
    }
    return out;
  }, { handle, endpoint, pageSize, maxPages });
}

export async function mediumList(session, cfg, _args, log) {
  const s = cfg.sync?.medium || {};
  const handle = cfg.workspace_settings?.accounts?.medium?.handle;
  if (!handle) throw new Error("workspace setting accounts.medium.handle is empty");
  const rows = await session.run(mediumStories, [{ url: s.list_url, timeout: cfg.browser.navigation_timeout_ms,
    waitUntil: cfg.browser.wait_until, handle, endpoint: s.endpoint || "/_/graphql", pageSize: s.page_size || 25, maxPages: s.max_pages || 20 }]);
  log(`medium: ${rows.length} published stories`);
  return { items: rows };
}

export async function newsletterList(session, cfg, _args, log) {
  const s = cfg.sync?.linkedin_newsletter || {};
  const url = s.list_url || cfg.workspace_settings?.accounts?.linkedin?.newsletter_url;
  if (!url) throw new Error("no newsletter address: set accounts.linkedin.newsletter_url in the workspace settings");
  const rows = await session.run(scrollCollect, [{ ...base(cfg), url, ready: 'a[href*="/pulse/"]', more: s.more_button,
    collect: `[...document.querySelectorAll('a[href*="/pulse/"]')]
      .map((a) => ({ url: a.href.split("?")[0], title: a.innerText.trim().split("\\n")[0] })).filter((r) => r.title)` }]);
  log(`newsletter: ${rows.length} editions`);
  return { items: rows };
}

export async function linkedinList(session, cfg, _args, log) {
  const li = cfg.platforms.linkedin;
  const profile = cfg.workspace_settings?.accounts?.linkedin?.profile;
  if (!profile) throw new Error("workspace setting accounts.linkedin.profile is empty");
  const rows = await session.run(scrollCollect, [{ ...base(cfg), url: li.activity_url.replace("{profile}", profile),
    more: cfg.sync?.linkedin?.more_button, ready: 'a[href*="/analytics/post-summary/urn:li:activity:"]',
    collect: `(() => {
      const sel = 'a[href*="/analytics/post-summary/urn:li:activity:"]';
      return [...document.querySelectorAll(sel)].map((a) => {
        let el = a;
        while (el.parentElement && el.parentElement.querySelectorAll(sel).length === 1) el = el.parentElement;
        const id = (a.href.match(/activity:(\\d+)/) || [])[1];
        return id ? { id, url: "https://www.linkedin.com/feed/update/urn:li:activity:" + id + "/", text: el.innerText.slice(0, 1500) } : null;
      }).filter(Boolean);
    })()` }]);
  log(`linkedin: ${rows.length} posts on the activity page`);
  return { items: rows };
}

export async function xList(session, cfg, _args, log) {
  const handle = cfg.workspace_settings?.accounts?.x?.handle || cfg.workspace_settings?.accounts?.x?.profile;
  if (!handle) throw new Error("workspace setting accounts.x.handle is empty");
  const h = handle.replace(/^@/, "");
  const rows = await session.run(scrollCollect, [{ ...base(cfg), url: `https://x.com/${h}`, ready: "article",
    collect: `[...document.querySelectorAll("article")].map((a) => {
      if (a.querySelector('[data-testid="socialContext"]')) return null;  // reposts of others
      const link = [...a.querySelectorAll('a[href*="/status/"]')].map((x) => x.getAttribute("href")).find((x) => /^\\/${h}\\/status\\/\\d+$/i.test(x));
      if (!link) return null;
      return { url: "https://x.com" + link, time: a.querySelector("time")?.getAttribute("datetime") || null,
        text: ((a.querySelector('[data-testid="tweetText"]') || a.querySelector('div[dir="auto"][lang]'))?.innerText || "").slice(0, 600) };
    }).filter(Boolean)` }]);
  log(`x: ${rows.length} posts on the profile`);
  return { items: rows };
}
