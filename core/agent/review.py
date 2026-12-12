"""The model review a post gets before it is published: one prompt, built in one place.

The base prompt is neutral. It asks only for problems nearly every writer would want caught (typos, broken or cut-off
text, contradictions with a source text). Style preferences are never built in: they come from the writer's own
rules, namely the rule files in the workspace whose header lists `review` under `used_by`, and the choices in the
writer's automatic checks (`.farocast/lint.yaml`).
"""
from __future__ import annotations

import pathlib
from typing import Any, Dict, Optional

BASE = """You review a short social post before it is published. Report only real problems:
misspelt words, stray or doubled characters, broken words, a missing space, text that is cut off or garbled, and
statements that contradict the source text when one is given. Also report breaks of the writer's own rules below.
Do not report style or taste that those rules do not mention, and do not rewrite for taste.
Answer with JSON only: {"ok": true|false, "issues": ["..."], "corrected": "<text with only those fixes>"}"""

NO_RULES = "The writer has set no style rules, so check only for the problems above."


def style_from_lint(lint) -> str:
    """The style choices in the writer's automatic checks, as plain sentences for the model."""
    lines = []
    if getattr(lint, "forbid_em_dash", False):
        lines.append("- The writer does not use em dashes.")
    if getattr(lint, "forbid_emoji", False):
        lines.append("- The writer does not use emoji.")
    if getattr(lint, "forbid_currency_symbols", False):
        lines.append("- Amounts use currency codes such as USD or EUR, not symbols.")
    phrases = list(getattr(lint, "banned_phrases", None) or [])
    if phrases:
        lines.append("- Words and phrases the writer avoids: " + ", ".join(repr(p) for p in phrases[:40]) + ".")
    return "\n".join(lines)


def writer_rules(cfg: Dict[str, Any], platform: Optional[str]) -> str:
    """Rule files for the review job plus the lint profile's style choices; empty when the writer set none."""
    root = ((cfg.get("workspace") or {}).get("root") or "").strip()
    if not root:
        return ""
    root_path = pathlib.Path(root).expanduser()
    parts = []
    try:
        import rulefiles
        text = rulefiles.rules_for(rulefiles.rules_dir(root_path, cfg.get("workspace_settings")), platform, "review")
        if text.strip():
            parts.append(text.strip())
    except Exception:  # an unreadable rule file must not stop the review itself
        pass
    try:
        from content_lint import load_config
        style = style_from_lint(load_config(root_path))
        if style:
            parts.append("## From your automatic checks\n" + style)
    except Exception:
        pass
    return "\n\n".join(parts)


def build_prompt(cfg: Dict[str, Any], platform: Optional[str] = None, rules: Optional[str] = None) -> str:
    """The system prompt for the review. `rules` overrides what is read from the workspace (tests, previews)."""
    rules = writer_rules(cfg, platform) if rules is None else rules
    return BASE + "\n\nThe writer's own rules:\n" + (rules.strip() or NO_RULES)


def user_message(text: str, source: Optional[str] = None) -> str:
    if not source:
        return text
    return f"Post:\n{text}\n\nSource text (the post must not contradict it):\n{source[:6000]}"
