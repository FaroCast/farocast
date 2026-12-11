// Google Images: runs a search in the worker's own tab group and returns the thumbnails with the pages they come
// from. Google does not say under which licence an image may be used, so Studio marks every result as unknown.
// The search address and pauses are settings (images.search.sources.google).

async function collect(page, { url, timeout, waitUntil, pause, scrolls, limit }) {
  await page.goto(url, { timeout, waitUntil });
  await page.waitForTimeout(pause);
  if (/consent\.google\./.test(page.url())) return { consent: true, items: [] };
  for (let i = 0; i < scrolls; i++) {
    await page.evaluate(() => window.scrollBy(0, window.innerHeight * 2));
    await page.waitForTimeout(pause);
  }
  const items = await page.evaluate(({ limit }) => {
    const isGoogle = (h) => /(^|\.)google\.[a-z.]+$|(^|\.)gstatic\.com$|(^|\.)googleusercontent\.com$/.test(h);
    const host = (u) => { try { return new URL(u).hostname.replace(/^www\./, ""); } catch { return null; } };
    const out = [];
    const seen = new Set();
    // Each result is a container carrying the page it came from (data-lpage); its first real image is the thumbnail,
    // the first two lines of its text are the title and the site.
    for (const el of document.querySelectorAll("[data-lpage]")) {
      if (out.length >= limit) break;
      const page_url = el.getAttribute("data-lpage");
      if (!/^https?:/.test(page_url || "") || seen.has(page_url)) continue;
      const img = [...el.querySelectorAll("img")].find((i) => (i.naturalWidth || 0) >= 40);
      if (!img) continue;
      seen.add(page_url);
      // Badges such as "Seen" or "6 days ago" (in the browser's language) sit above the title: the site is the last
      // line and the title the longest line before it.
      const lines = el.innerText.trim().split("\n").map((x) => x.trim()).filter(Boolean);
      const site = lines.length > 1 ? lines[lines.length - 1] : null;
      const title = (lines.length > 1 ? lines.slice(0, -1) : lines).reduce((a, b) => (b.length > a.length ? b : a), "") || img.alt || null;
      out.push({ page_url, image_url: null, thumb_url: img.currentSrc || img.src, title, site, domain: host(page_url),
        docid: el.getAttribute("data-docid"), _el: el, _img: img });
    }
    return out.map(({ _el, _img, ...r }) => r);
  }, { limit });
  // The original image of each result is in the page's own data, right after its thumbnail, as
  // ["https://...", height, width] near the result's data-docid. Read there, no clicks: a background tab never loads
  // the preview panel's original.
  const originals = await page.evaluate((ids) => {
    const html = document.documentElement.innerHTML;
    const isGoogle = (u) => { try { return /(^|\.)gstatic\.com$|(^|\.)google\.[a-z.]+$|(^|\.)googleusercontent\.com$/.test(new URL(u).hostname); } catch { return true; } };
    return ids.map((id) => {
      if (!id) return null;
      let p = -1;
      for (let k = 0; k < 8 && (p = html.indexOf(id, p + 1)) >= 0;) {
        k++;
        // the window ends where another result's id starts, so one result never takes the next one's image
        let seg = html.slice(p + id.length, p + 3000);
        for (const other of ids) {
          const at = other && other !== id ? seg.indexOf(other) : -1;
          if (at >= 0) seg = seg.slice(0, at);
        }
        for (const m of seg.matchAll(/\["(https?:\/\/[^"]+?)",(\d+),(\d+)\]/g)) {
          let url;
          try { url = JSON.parse(`"${m[1]}"`); } catch { continue; }
          if (!isGoogle(url)) return { url, h: +m[2], w: +m[3] };
        }
      }
      return null;
    });
  }, items.map((r) => r.docid));
  items.forEach((r, i) => {
    const o = originals[i];
    if (o) Object.assign(r, { image_url: o.url, width: o.w, height: o.h });
    delete r.docid;
  });
  return { consent: false, items };
}

export async function search(session, cfg, { url, limit = 20 }, log) {
  const sc = cfg.images?.search?.sources?.google || {};
  if (!url || !/^https:\/\/www\.google\.[a-z.]+\/search\?/.test(url)) throw new Error("not a Google search address");
  const b = cfg.browser;
  const r = await session.run(collect, [{ url, timeout: b.navigation_timeout_ms, waitUntil: b.wait_until,
    pause: sc.pause_ms || 1500, scrolls: sc.scrolls ?? 2, limit: Math.max(1, Math.min(limit, 50)) }]);
  if (r.consent) throw new Error("Google is asking about cookies in this Chrome. Open google.com there once, answer it, then search again.");
  log(`google images: ${r.items.length} results, ${r.items.filter((x) => x.image_url).length} with the original image`);
  return { items: r.items };
}
