// Farocast desktop: Studio in its own window, with a tray icon. Started by `farocast desktop`, which makes sure the
// local server runs and passes its address here. The window only shows that local address; every other link opens
// in your usual browser.
const { app, BrowserWindow, Menu, Tray, nativeImage, shell } = require("electron");
const { execFile } = require("node:child_process");
const path = require("node:path");

const URL_BASE = process.env.FAROCAST_URL || "http://127.0.0.1:8765";
// The launcher passes the API token; the page keeps it and drops it from the address (core/studio_api/security.py).
const START_URL = `${URL_BASE}/studio/${process.env.FAROCAST_API_TOKEN ? `#farocast-token=${process.env.FAROCAST_API_TOKEN}` : ""}`;
const CLI = process.env.FAROCAST_CLI || "farocast";
const KEEP = process.env.FAROCAST_KEEP_RUNNING === "1";
const icon = nativeImage.createFromPath(path.join(__dirname, "icon-256.png"));
let win = null;
let tray = null;
let quitting = false;

if (!app.requestSingleInstanceLock()) app.quit();
app.on("second-instance", () => show());
app.setName("Farocast");

function local(url) {
  try { return new URL(url).origin === new URL(URL_BASE).origin; } catch { return false; }
}

function show() {
  if (!win) return createWindow();
  if (win.isMinimized()) win.restore();
  win.show();
  win.focus();
}

function createWindow() {
  win = new BrowserWindow({
    width: 1360, height: 880, minWidth: 960, minHeight: 640, title: "Farocast", icon,
    backgroundColor: "#F6F4EF", autoHideMenuBar: true, show: false,
    webPreferences: { contextIsolation: true, nodeIntegration: false, sandbox: true, spellcheck: true },
  });
  win.once("ready-to-show", () => win.show());
  win.webContents.setWindowOpenHandler(({ url }) => {
    if (local(url)) { win.loadURL(url); } else if (/^https?:/.test(url)) { shell.openExternal(url); }
    return { action: "deny" };
  });
  win.webContents.on("will-navigate", (e, url) => {
    if (!local(url)) { e.preventDefault(); if (/^https?:/.test(url)) shell.openExternal(url); }
  });
  win.webContents.on("did-fail-load", () => setTimeout(() => win && win.loadURL(START_URL), 1500));
  win.on("close", (e) => {
    if (KEEP && !quitting) { e.preventDefault(); win.hide(); }
  });
  win.on("closed", () => { win = null; });
  win.loadURL(START_URL);
}

function createTray() {
  tray = new Tray(icon.resize({ width: 22, height: 22 }));
  tray.setToolTip(`Farocast (${URL_BASE})`);
  tray.setContextMenu(Menu.buildFromTemplate([
    { label: "Open Farocast", click: show },
    { label: "Open in web browser", click: () => shell.openExternal(`${URL_BASE}/studio/`) },
    { type: "separator" },
    { label: "Close window", visible: KEEP, click: () => win && win.hide() },
    { label: "Stop Farocast and quit", click: () => { quitting = true; execFile(CLI, ["stop"], () => app.quit()); } },
  ]));
  tray.on("click", show);
}

app.whenReady().then(() => {
  Menu.setApplicationMenu(null);
  createWindow();
  try { createTray(); } catch { /* no tray on this desktop: the window still works */ }
  app.on("activate", show);
});
app.on("before-quit", () => { quitting = true; });
app.on("window-all-closed", () => { if (!KEEP) app.quit(); });
