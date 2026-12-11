// Same settings as the Python side (shared/cf_config): config/defaults.yaml < config/local.yaml (or
// $FAROCAST_CONFIG) < workspace .farocast/workspace.yaml as `workspace_settings`; ${NAME} from the environment.
// Keys and tokens: the real environment first, then $FAROCAST_HOME/secrets.env (edited in Studio > Settings > Keys), then
// the repo-root .env of older installs as a read-only fallback. Values are never printed.
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import YAML from "yaml";

export const REPO = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..", "..");
const LEGACY_ENV = path.join(REPO, ".env");

function readEnvFile(file) {
  const out = {};
  try {
    for (const line of fs.readFileSync(file, "utf8").split("\n")) {
      const m = line.trim().match(/^([A-Z0-9_]+)=(.*)$/);
      if (m) out[m[1]] = m[2].trim();
    }
  } catch { /* no such file */ }
  return out;
}

// Farocast's data folder, resolved as cf_config.cf_home() does: $FAROCAST_HOME, else FAROCAST_HOME from the old .env, else
// ~/.local/share/farocast.
export function cfHome() {
  const v = process.env.FAROCAST_HOME || readEnvFile(LEGACY_ENV).FAROCAST_HOME;
  return v ? (v.startsWith("~") ? path.join(os.homedir(), v.slice(1)) : v) : path.join(os.homedir(), ".local", "share", "farocast");
}

// Fill process.env from the key files; names already set win, so the environment comes first, then secrets.env.
export function loadEnvFiles() {
  const apply = (vars, skip = []) => {
    for (const [k, v] of Object.entries(vars)) if (v && !skip.includes(k) && process.env[k] === undefined) process.env[k] = v;
  };
  apply(readEnvFile(path.join(cfHome(), "secrets.env")), ["FAROCAST_HOME"]);
  apply(readEnvFile(LEGACY_ENV));
}

const isObj = (v) => v && typeof v === "object" && !Array.isArray(v);
function merge(a, b) {
  const out = { ...a };
  for (const [k, v] of Object.entries(b || {})) out[k] = isObj(v) && isObj(out[k]) ? merge(out[k], v) : v;
  return out;
}
function expand(node) {
  if (Array.isArray(node)) return node.map(expand);
  if (isObj(node)) return Object.fromEntries(Object.entries(node).map(([k, v]) => [k, expand(v)]));
  if (typeof node === "string") return node.replace(/\$\{([A-Z0-9_]+)\}/g, (_, n) => process.env[n] ?? "");
  return node;
}
const readYaml = (p) => (fs.existsSync(p) ? YAML.parse(fs.readFileSync(p, "utf8")) || {} : {});
export const expandHome = (p) => (p && p.startsWith("~") ? path.join(os.homedir(), p.slice(1)) : p);

export function loadConfig() {
  loadEnvFiles();
  process.env.FAROCAST_HOME ??= cfHome();
  let cfg = merge(readYaml(path.join(REPO, "config", "defaults.yaml")),
    readYaml(process.env.FAROCAST_CONFIG || path.join(REPO, "config", "local.yaml")));
  const root = expandHome(cfg.workspace?.root);
  if (root) cfg.workspace_settings = readYaml(path.join(root, cfg.workspace.config_dir || ".farocast", "workspace.yaml"));
  return expand(cfg);
}

export const repoPath = (p) => (path.isAbsolute(p) ? p : path.join(REPO, p));
