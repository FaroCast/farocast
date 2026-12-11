// Records the Farocast demo: the setup wizard, then a tour of Studio, as one video plus a list of scene times.
//
//   FAROCAST_URL=http://127.0.0.1:8799 node scripts/demo/record.mjs out/
//
// Start from a fresh FAROCAST_HOME (setup not finished) with a model server the wizard can find. The script types and
// clicks like a person, with a visible pointer, and writes out/demo.webm and out/scenes.json (start second and
// caption of each scene) for compose.sh.
import { chromium } from "../../core/worker/node_modules/playwright/index.mjs";
import fs from "node:fs";
import path from "node:path";

const BASE = process.env.FAROCAST_URL || "http://127.0.0.1:8765";
const OUT = path.resolve(process.argv[2] || "demo-out");
const W = 1440, H = 900;
fs.mkdirSync(OUT, { recursive: true });

const browser = await chromium.launch();
const ctx = await browser.newContext({ viewport: { width: W, height: H }, deviceScaleFactor: 1,
  recordVideo: { dir: OUT, size: { width: W, height: H } } });
const t0 = Date.now();
const scenes = [];
const scene = (caption) => { scenes.push({ at: (Date.now() - t0) / 1000, caption }); console.log(`[${((Date.now() - t0) / 1000).toFixed(1)}s] ${caption}`); };

// A visible pointer and click ripple: headless recordings have no cursor of their own.
await ctx.addInitScript(() => {
  const css = `#__cur{position:fixed;z-index:2147483647;width:22px;height:22px;margin:-3px 0 0 -3px;pointer-events:none;
    background:url("data:image/svg+xml;utf8,<svg xmlns='http://www.w3.org/2000/svg' width='22' height='22'><path d='M3 2l15 9-7 1.5L8 20z' fill='%2313243A' stroke='white' stroke-width='1.5'/></svg>") no-repeat;
    transition:left .45s cubic-bezier(.3,.7,.3,1),top .45s cubic-bezier(.3,.7,.3,1)}
    .__rip{position:fixed;z-index:2147483646;width:34px;height:34px;margin:-17px 0 0 -17px;border-radius:50%;pointer-events:none;
    background:rgba(14,116,112,.28);animation:__r .5s ease-out forwards}@keyframes __r{from{transform:scale(.3);opacity:1}to{transform:scale(1.4);opacity:0}}`;
  const add = () => {
    if (document.getElementById("__cur")) return;
    const s = document.createElement("style"); s.textContent = css; document.head.appendChild(s);
    const c = document.createElement("div"); c.id = "__cur"; c.style.left = "720px"; c.style.top = "450px"; document.body.appendChild(c);
    addEventListener("mousemove", (e) => { c.style.left = e.clientX + "px"; c.style.top = e.clientY + "px"; }, true);
    addEventListener("mousedown", (e) => { const r = document.createElement("div"); r.className = "__rip";
      r.style.left = e.clientX + "px"; r.style.top = e.clientY + "px"; document.body.appendChild(r); setTimeout(() => r.remove(), 600); }, true);
  };
  if (document.readyState === "loading") addEventListener("DOMContentLoaded", add); else add();
});

const page = await ctx.newPage();
const wait = (ms) => page.waitForTimeout(ms);
const glide = async (loc) => {
  await loc.scrollIntoViewIfNeeded();
  const b = await loc.boundingBox();
  await page.mouse.move(b.x + b.width / 2, b.y + b.height / 2, { steps: 18 });
  await wait(250);
};
const click = async (loc) => { await glide(loc); await loc.click(); await wait(500); };
const type = async (loc, text) => { await click(loc); await loc.fill(""); await loc.pressSequentially(text, { delay: 55 }); await wait(300); };
const button = (name) => page.getByRole("button", { name, exact: true });

// ---- Setup wizard ----
await page.goto(`${BASE}/studio/`);
await page.waitForURL(/welcome/);
await wait(1200);
scene("Five steps on first start. Step 1: your writing, a plain folder of Markdown");
await type(page.getByPlaceholder("Alex Writer"), "Alex Writer");
await click(page.getByText("Start with the sample"));
await glide(page.locator("input.font-mono"));
await wait(700);
await click(button("Copy the sample"));
await page.getByText(/^Found \d+ projects?/).first().waitFor();
await wait(1500);
await click(button("Next"));

scene("Step 2: a model on this computer, on your network, or hosted. Here, Ollama on a GPU box via a tunnel");
await page.getByText(/models? at/).first().waitFor({ timeout: 20000 });
await wait(1200);
const everyday = page.locator("select").filter({ has: page.locator("option", { hasText: "gemma3:4b" }) }).first();
await glide(everyday);
await everyday.selectOption({ label: "gemma3:4b (Ollama)" });
await wait(600);
await click(page.getByRole("button", { name: "Test" }).first());
await page.getByText(/" in \d+\.\d s/).first().waitFor({ timeout: 120000 });
await wait(2200);
await click(button("Save and continue"));

scene("Step 3: the places you publish. Official APIs where they exist, and you stay in charge everywhere else");
await wait(800);
for (const name of ["Bluesky", "Mastodon", "LinkedIn"]) {
  await click(page.getByLabel(name, { exact: true }));
}
await type(page.getByPlaceholder("you.bsky.social"), "alex.bsky.social");
await type(page.getByPlaceholder("https://mastodon.social"), "https://mastodon.social");
const li = page.locator("li").filter({ has: page.getByLabel("LinkedIn", { exact: true }) });
const liMethod = li.locator("select");
await glide(liMethod);
await liMethod.selectOption("browser");
await wait(2600); // the risk warning: browser mode is off until you accept it, per platform
await liMethod.selectOption("manual");
await wait(900);
await click(button("Save and continue"));

scene("Step 4: safety. Approval stays on, daily caps, quiet hours, nothing runs on its own unless you say so");
await wait(800);
const quiet = page.getByLabel("Quiet hours");
await glide(quiet);
await quiet.check();
await wait(500);
const times = page.locator('input[type="time"]');
await times.nth(0).fill("22:00"); await wait(300);
await times.nth(1).fill("07:00"); await wait(1200);
await click(button("Save and continue"));

scene("Step 5: every action goes to an activity log, with desktop pop-ups for anything you did not start");
await wait(2200);
await click(button("Finish and open Studio"));
await page.waitForURL(/\/studio\/$/);

// ---- Studio ----
scene("Home: what waits for you, what went live, and how it did");
await wait(3000);
await page.mouse.wheel(0, 500); await wait(1500); await page.mouse.wheel(0, -500); await wait(800);

scene("Write: posts for each platform, drafted from your article by your own model");
await click(page.getByRole("link", { name: "Write", exact: true }));
await wait(800);
const topic = page.locator("#topic");
await glide(topic);
await topic.selectOption("local-first-writing");
await wait(900);
await click(page.getByRole("radio").first());
await click(button("Write the posts"));
await page.getByText(/ollama:gemma3:4b|gemma3/).first().waitFor({ timeout: 180000 }).catch(() => {});
await wait(4500);
await page.mouse.wheel(0, 350); await wait(1800); await page.mouse.wheel(0, -350); await wait(600);
await click(button("Send all for approval"));
await wait(1500);

scene("Approvals: nothing goes live until you approve it. API platforms post, others copy and open");
await page.goto(`${BASE}/studio/approvals/`);
await wait(3500);
await page.mouse.wheel(0, 400); await wait(2000); await page.mouse.wheel(0, -400); await wait(800);
await glide(page.getByRole("button", { name: /^Copy and open/ }).first()); await wait(1500);

scene("Projects: every piece of writing, its stage, and where it is live");
await click(page.getByRole("link", { name: "Projects", exact: true }));
await wait(3500);

scene("Settings: see which model does each job, and whether your words stay local");
await page.goto(`${BASE}/studio/settings/?tab=routing`);
await wait(4000);

fs.writeFileSync(path.join(OUT, "scenes.json"), JSON.stringify({ duration: (Date.now() - t0) / 1000, scenes }, null, 1));
const video = page.video();
await ctx.close();
await browser.close();
fs.renameSync(await video.path(), path.join(OUT, "demo.webm"));
console.log(`wrote ${path.join(OUT, "demo.webm")}`);
