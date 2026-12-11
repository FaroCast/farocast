// Substack: read the latest posts of a publication (works logged in or out).
async function latest(page, { url, timeout, limit, waitUntil }) {
  await page.goto(url + "/", { waitUntil, timeout });
  return await page.evaluate(async (limit) => {
    const c = new AbortController(); const t = setTimeout(() => c.abort(), 15000);
    try {
      const r = await fetch(`/api/v1/archive?sort=new&limit=${limit}`, { credentials: "include", signal: c.signal });
      const body = r.ok ? await r.json() : null;
      const list = Array.isArray(body) ? body : (body && (body.posts || body.items)) || [];
      return { status: r.status, posts: list.slice(0, limit).map((p) => ({ title: p.title, slug: p.slug,
        date: (p.post_date || "").slice(0, 10), url: p.canonical_url, reactions: p.reaction_count,
        comments: p.comment_count, restacks: p.restacks })) };
    } catch (e) { return { status: "error " + e.name, posts: [] }; } finally { clearTimeout(t); }
  }, limit);
}

export async function check(session, cfg, { publication, limit = 5 }) {
  const pub = publication || cfg.workspace_settings?.accounts?.substack?.main;
  if (!pub) throw new Error("workspace setting accounts.substack.main is empty");
  const url = cfg.platforms.substack.url_template.replace("{publication}", pub);
  return await session.run(latest, [{ url, timeout: cfg.browser.navigation_timeout_ms, limit, waitUntil: cfg.browser.wait_until }]);
}

// Numbers for posts on one publication, from the same archive the publication page reads: reactions, comments and
// restacks per post (views are only in the logged-in dashboard and are not read here).
async function archiveNumbers(page, { url, timeout, waitUntil, pages, perPage }) {
  await page.goto(url + "/", { waitUntil, timeout });
  return await page.evaluate(async ({ pages, perPage }) => {
    // Paging: since December 2026 the archive takes a cursor (body.nextCursor) and rejects any offset, even 0;
    // older publications answered a bare list and took an offset. Both are handled.
    const out = {};
    let cursor = null;
    for (let i = 0; i < pages; i++) {
      const c = new AbortController(); const t = setTimeout(() => c.abort(), 15000);
      try {
        const q = cursor ? `&cursor=${encodeURIComponent(cursor)}` : i ? `&offset=${i * perPage}` : "";
        const r = await fetch(`/api/v1/archive?sort=new&limit=${perPage}${q}`, { credentials: "include", signal: c.signal });
        if (!r.ok) { out.__error = `archive answered ${r.status}`; break; }
        const body = await r.json();
        const list = Array.isArray(body) ? body : (body && (body.posts || body.items)) || [];
        for (const p of list) out[p.slug] = { reactions: p.reaction_count ?? null, comments: (p.comment_count ?? 0) + (p.child_comment_count ?? 0), reposts: p.restacks ?? null };
        cursor = (!Array.isArray(body) && body?.nextCursor) || null;
        if (list.length < perPage || (!Array.isArray(body) && !cursor)) break;
      } catch (e) { out.__error = `archive: ${e.name}`; break; } finally { clearTimeout(t); }
    }
    // The publisher dashboard's own list (Posts > Published) adds views, email opens and clicks per post. Only the
    // publication's owner gets it; anyone else keeps the archive numbers above.
    for (let i = 0; i < pages; i++) {
      const c = new AbortController(); const t = setTimeout(() => c.abort(), 15000);
      try {
        const r = await fetch(`/api/v1/post_management/published?offset=${i * perPage}&limit=${perPage}&order_by=post_date&order_direction=desc`,
          { credentials: "include", signal: c.signal });
        if (!r.ok) { out.__dashboard = `dashboard answered ${r.status} (not signed in as the publication's owner?)`; break; }
        const list = (await r.json()).posts || [];
        for (const p of list) {
          const st = p.stats || {};
          out[p.slug] = { ...(out[p.slug] || {}),
            reactions: p.reaction_count ?? out[p.slug]?.reactions ?? null,
            comments: (p.comment_count ?? 0) + (p.child_comment_count ?? 0),
            reposts: st.restacks ?? out[p.slug]?.reposts ?? null,
            impressions: st.views ?? null, views: st.views ?? null, shares: st.shares ?? null, clicks: st.clicks ?? null,
            email_sends: st.sent ?? null, email_opens: st.opened ?? null,
            email_open_rate: typeof st.open_rate === "number" ? Math.round(st.open_rate * 1000) / 10 : null,
            signups: st.signups ?? null, subscribes: st.subscribes ?? null, followers_gained: st.subscribes ?? null };
        }
        if (list.length < perPage) break;
      } catch (e) { out.__dashboard = `dashboard: ${e.name}`; break; } finally { clearTimeout(t); }
    }
    return out;
  }, { pages, perPage });
}

export async function metrics(session, cfg, { urls }, log) {
  const m = cfg.metrics || {};
  const out = {};
  // group the links by publication (yourname.substack.com, a custom domain, ...)
  const byHost = {};
  for (const u of urls) {
    try { const x = new URL(u); (byHost[x.origin] ||= []).push(u); } catch { out[u] = { error: "not a link" }; }
  }
  for (const [origin, list] of Object.entries(byHost)) {
    let nums = {};
    try {
      nums = await session.run(archiveNumbers, [{ url: origin, timeout: cfg.browser.navigation_timeout_ms, waitUntil: cfg.browser.wait_until,
        pages: m.substack_pages || 4, perPage: 25 }]);
    } catch (e) { for (const u of list) out[u] = { error: String(e.message || e).split("\n")[0] }; continue; }
    const problem = nums.__error; delete nums.__error;
    const dash = nums.__dashboard; delete nums.__dashboard;
    if (dash) log(`${origin}: ${dash}; reactions and comments only`);
    for (const u of list) {
      const slug = (new URL(u).pathname.match(/\/p\/([^/?#]+)/) || [])[1];
      out[u] = slug && nums[slug] ? nums[slug] : { error: problem || "not in the publication's archive" };
    }
    log(`${origin}: ${Object.keys(nums).length} posts in the archive, ${list.length} asked${problem ? ` (${problem})` : ""}`);
  }
  return { metrics: out };
}

