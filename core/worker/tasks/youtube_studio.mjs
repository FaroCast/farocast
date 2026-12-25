// YouTube Studio in your own Chrome, through the Playwright Extension (the Farocast tab group), for the two steps the
// YouTube Data API can refuse for a channel: a custom thumbnail and a captions file. Experimental and off unless
// experimental.youtube_studio is on (core/agent/youtube_steps.py decides when to call these tasks). Nothing signs in
// here: Studio uses the Google session already in that Chrome, the same way the X, LinkedIn and Substack tasks do.
//
// Safety:
//  * Before anything else the channel Studio opens is compared with channel_id. Another channel (a brand channel of
//    the same Google account, say) stops the task before any change.
//  * check is read-only. thumbnail and captions change nothing unless live is true, and they never touch
//    channel-wide settings ("Make this the default for my channel" is always unticked).
//  * Phone verification, codes and passwords are yours: when Studio asks for one the task stops and says so.
//  * Every task ends by sending its tab to about:blank, so Studio tabs do not pile up in the group; a live change that
//    failed keeps its page, so you can see what Studio showed.

// Leave Studio when a task ends. The tab goes to about:blank and stays the worker's tab, so the next task reuses it.
// Closing it does not work reliably through the extension: Playwright forgets the page but Chrome can keep the tab,
// and the next task then opens one more.
async function leaveStudio(session, log) {
  try {
    await session.runOnce(async (page) => { await page.goto("about:blank"); return page.url(); }, [], 20000);
    log("left Studio (tab on about:blank)");
  } catch (e) { log(`could not leave the Studio page: ${String(e.message || e).split("\n")[0].slice(0, 160)}`); }
}

// Run `work`, then leave Studio: always after a read-only task, and after a live change only when it worked.
async function thenLeave(session, log, keepOnError, work) {
  let ok = false;
  try { const r = await work(); ok = !(r && r.ok === false); return r; }
  finally { if (ok || !keepOnError) await leaveStudio(session, log); else log("Studio page kept open to look at"); }
}

async function openChannel(page, { channel_id, timeout, waitUntil }) {
  await page.goto("https://studio.youtube.com/", { timeout, waitUntil });
  await page.waitForURL(/studio\.youtube\.com\/channel\/UC|accounts\.google\.com/, { timeout }).catch(() => {});
  const url = page.url();
  if (/accounts\.google\.com/.test(url)) return { signed_in: false, url };
  const id = (url.match(/\/channel\/(UC[0-9A-Za-z_-]{22})/) || [])[1] || null;
  return { signed_in: true, channel: id, channel_ok: !!id && id === channel_id, url };
}

async function openVideo(page, { video_id, timeout, waitUntil }) {
  await page.goto(`https://studio.youtube.com/video/${video_id}/edit`, { timeout, waitUntil });
  const title = page.locator("#title-textarea, ytcp-social-suggestions-textbox#title-textarea").first();
  const ok = await title.waitFor({ state: "visible", timeout }).then(() => true).catch(() => false);
  return { video_open: ok, url: page.url() };
}

function nav(cfg) { return { timeout: cfg.browser.navigation_timeout_ms, waitUntil: cfg.browser.wait_until }; }

async function guard(session, cfg, args, log) {
  if (!args.channel_id) throw new Error("channel_id is required: the task never guesses the channel");
  const ch = await session.run(openChannel, [{ channel_id: args.channel_id, ...nav(cfg) }]);
  if (!ch.signed_in) throw new Error("this Chrome is not signed in to YouTube; sign in once in your own Chrome");
  if (!ch.channel_ok) throw new Error(`Studio opened channel ${ch.channel}, not ${args.channel_id}; switch channel in Studio. Nothing was changed`);
  log(`channel confirmed: ${ch.channel}`);
  return ch;
}

// Read only: is Chrome signed in, is it the right channel, does the video's Details page open.
export async function check(session, cfg, args, log) {
  return thenLeave(session, log, false, async () => {
    const ch = await session.run(openChannel, [{ channel_id: args.channel_id, ...nav(cfg) }]);
    if (!ch.signed_in || !ch.channel_ok || !args.video_id) return { ...ch, dry_run: true };
    const v = await session.run(openVideo, [{ video_id: args.video_id, ...nav(cfg) }]);
    log(`video ${args.video_id}: ${v.video_open ? "Details page open" : "Details page did not open"}`);
    return { ...ch, ...v, dry_run: true };
  });
}

// Custom thumbnail from a file on this computer (the same computer as Chrome, so Chrome can read the path).
export async function thumbnail(session, cfg, args, log) {
  return thenLeave(session, log, !!args.live, () => thumbnailSteps(session, cfg, args, log));
}

async function thumbnailSteps(session, cfg, args, log) {
  await guard(session, cfg, args, log);
  if (!args.path) throw new Error("path to the image is required");
  return session.run(async (page, a) => {
    await page.goto(`https://studio.youtube.com/video/${a.video_id}/edit`, { timeout: a.timeout, waitUntil: a.waitUntil });
    const input = page.locator("ytcp-thumbnails-compact-editor-uploader input[type=file], #file-loader").first();
    await input.waitFor({ state: "attached", timeout: a.timeout });
    if (await page.getByText(/verify your phone number/i).first().isVisible().catch(() => false))
      return { ok: false, error: "Studio asks for phone verification; that step is yours" };
    if (!a.live) return { ok: true, dry_run: true, found: "thumbnail upload control" };
    await input.setInputFiles(a.path);
    const save = page.locator("#save").first();
    await save.waitFor({ state: "visible", timeout: a.timeout });
    await page.waitForFunction(() => !document.querySelector("#save")?.hasAttribute("disabled"), null, { timeout: a.timeout });
    await save.click();
    await page.getByText(/changes saved/i).first().waitFor({ timeout: a.timeout }).catch(() => {});
    return { ok: true, dry_run: false };
  }, [{ ...args, ...nav(cfg) }], { idempotent: !args.live });
}

// Captions from a file with timing (.srt and the like), through Studio's Subtitles page.
export async function captions(session, cfg, args, log) {
  return thenLeave(session, log, !!args.live, () => captionsSteps(session, cfg, args, log));
}

async function captionsSteps(session, cfg, args, log) {
  await guard(session, cfg, args, log);
  if (!args.path) throw new Error("path to the captions file is required");
  return session.run(async (page, a) => {
    await page.goto(`https://studio.youtube.com/video/${a.video_id}/translations`, { timeout: a.timeout, waitUntil: a.waitUntil });
    const upload = page.getByRole("button", { name: /add|upload/i }).first();
    await upload.waitFor({ state: "visible", timeout: a.timeout });
    if (!a.live) return { ok: true, dry_run: true, found: "subtitles page" };
    // A video without a language first asks for one; "Make this the default for my channel" stays unticked.
    const lang = page.getByRole("button", { name: /set language|confirm/i }).first();
    if (await lang.isVisible().catch(() => false)) {
      const def = page.getByRole("checkbox", { name: /default for my channel/i }).first();
      if (await def.isChecked().catch(() => false)) await def.click();
      await lang.click();
    }
    await upload.click();
    await page.getByText(/upload file/i).first().click();
    await page.getByText(/with timing/i).first().click();
    await page.getByRole("button", { name: /continue/i }).first().click();
    const chooser = page.waitForEvent("filechooser", { timeout: a.timeout });
    await page.getByRole("button", { name: /select file|upload/i }).last().click();
    await (await chooser).setFiles(a.path);
    await page.getByRole("button", { name: /done|publish/i }).last().click();
    await page.getByText(/subtitles (uploaded|published)/i).first().waitFor({ timeout: a.timeout }).catch(() => {});
    return { ok: true, dry_run: false };
  }, [{ ...args, ...nav(cfg) }], { idempotent: !args.live });
}
