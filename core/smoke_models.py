"""Smoke-test every model in models.yaml: one tiny prompt each, report latency and the first words back.

Usage: python core/smoke_models.py [--only job1,job2] [--skip-large]
Large models (over ~40 GB) can evict others on a shared GPU box; --skip-large leaves them out.
"""
from __future__ import annotations

import argparse
import pathlib
import sys
import time

import yaml

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "shared"))

import cf_config  # noqa: E402

cf_config.load_dotenv()  # keys: environment first, then $FAROCAST_HOME/secrets.env, then the old repo-root .env
from llm_providers import get_provider  # noqa: E402

LARGE = {"gpt-oss:120b", "qwen3-next:80b", "mistral-large:123b", "llama4:scout", "deepseek-r1:70b", "qwen3.6:35b-a3b-bf16"}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", default="")
    ap.add_argument("--skip-large", action="store_true")
    args = ap.parse_args()
    cfg = yaml.safe_load((ROOT / "core" / "models.yaml").read_text())
    seen, failures = set(), 0
    only = {j for j in args.only.split(",") if j}
    unknown = only - set(cfg["jobs"])
    if unknown:  # QA 2026-12-09: a renamed job made --only run nothing and exit 0
        print(f"unknown job(s): {sorted(unknown)}; jobs are {sorted(cfg['jobs'])}")
        return 2
    for job, spec in cfg["jobs"].items():
        if only and job not in only:
            continue
        key = (spec["provider"], spec["model"])
        if key in seen:
            continue
        seen.add(key)
        if args.skip_large and spec["model"] in LARGE:
            print(f"SKIP  {job:18} {spec['provider']}:{spec['model']} (large)")
            continue
        t0 = time.time()
        try:
            p = get_provider(spec["provider"], model_override=spec["model"])
            r = p.chat([{"role": "user", "content": "Reply with exactly: ready"}], max_tokens=400, temperature=0)
            out = " ".join(r.text.split())[:60]
            print(f"OK    {job:18} {spec['provider']}:{spec['model']:22} {time.time()-t0:6.1f}s  {out!r}")
        except Exception as exc:  # report and continue: a smoke test should list every failure
            failures += 1
            print(f"FAIL  {job:18} {spec['provider']}:{spec['model']:22} {time.time()-t0:6.1f}s  {str(exc)[:120]}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
