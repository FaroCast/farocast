// Gemini image (experimental, off by default: experimental.gemini_images). Same safety as the ChatGPT task: the
// worker's one tab group in your own logged-in Chrome, a new chat each time, the prompt typed and checked before it is
// sent, nothing posted anywhere, and no password or other credential is ever typed: when Gemini is not logged in, the
// task stops and says so. Selectors and timings are settings
// (images.providers.gemini_chrome), since Gemini's page changes more often than its API.
import { imageChat } from "./chatgpt_image.mjs";

export async function generate(session, cfg, args, log) {
  const pc = cfg.images?.providers?.gemini_chrome || {};
  return imageChat(session, cfg, pc, args, log, { name: "Gemini", prefix: "gemini", url: "https://gemini.google.com/app" });
}
