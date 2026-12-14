"""Deterministic draft checker: catches mechanical problems before any human or model sees a draft.

No model, no network. The rules come from a YAML profile. Farocast ships a neutral default (`default.yaml`: an empty
post, leftover placeholders, broken links, platform length limits). Everything about style is off until the writer
turns it on in their own profile, `.farocast/lint.yaml` in the workspace, which is merged over the default.
`examples/rules/plain-style.yaml` is one optional set of style checks to start from. A finding is a prompt to look,
not an automatic rewrite.
"""

from __future__ import annotations

import pathlib
import re
import unicodedata
from dataclasses import dataclass, field
from typing import Dict, List, Optional

import yaml

HERE = pathlib.Path(__file__).resolve().parent


@dataclass
class Finding:
    rule: str
    severity: str  # "error" blocks approval, "warn" asks for a look
    message: str
    line: int = 0
    excerpt: str = ""


@dataclass
class LintConfig:
    banned_phrases: List[str] = field(default_factory=list)
    banned_regex: Dict[str, str] = field(default_factory=dict)  # a value starting "warn:" gives a warning
    warn_phrases: List[str] = field(default_factory=list)  # words with legitimate technical senses
    forbid_em_dash: bool = False
    forbid_emoji: bool = False
    forbid_currency_symbols: bool = False
    label_colon_frames: bool = False
    max_colons_per_paragraph: int = 0  # 0: no limit
    repeated_opener_run: int = 0  # 0: off
    empty_post: bool = True
    placeholders: List[str] = field(default_factory=list)  # regular expressions; a match blocks approval
    broken_links: bool = True
    char_limits: Dict[str, int] = field(default_factory=dict)
    require_link: Dict[str, bool] = field(default_factory=dict)
    long_form_platforms: List[str] = field(default_factory=lambda: ["substack", "medium", "linkedin_newsletter"])
    # Feed cut before "...more": {platform: {chars, lines, per_line}}. Approximations (the mobile cut, the stricter
    # one), taken from Polypost's platform specs (github.com/markrussinovich/Polypost, MIT, Dec 2026).
    fold: Dict[str, Dict[str, int]] = field(default_factory=dict)
    max_hashtags: Dict[str, int] = field(default_factory=dict)
    no_clickable_links: List[str] = field(default_factory=list)  # captions where a URL is plain text
    styled_letters: bool = True  # warn on Unicode bold/italic letters (screen readers spell them out)
    x_thread_numbering: bool = False  # True when "k/N" is typed into each tweet, so it counts toward 280


def _merge(base: dict, over: dict) -> dict:
    out = dict(base)
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = {**out[k], **v}
        elif isinstance(v, list) and isinstance(out.get(k), list) and k == "banned_phrases":
            out[k] = sorted(set(out[k]) | set(v))
        else:
            out[k] = v
    return out


def load_config(store_root: Optional[pathlib.Path] = None) -> LintConfig:
    data = yaml.safe_load((HERE / "default.yaml").read_text()) or {}
    if store_root:
        prof = pathlib.Path(store_root) / ".farocast" / "lint.yaml"
        if prof.exists():
            data = _merge(data, yaml.safe_load(prof.read_text()) or {})
    return LintConfig(**data)


_EMOJI = re.compile("[\U0001F300-\U0001FAFF\U00002600-\U000027BF\U0001F000-\U0001F2FF\U0001F900-\U0001F9FF⭐⭕‼⁉™ℹ〰〽️]")
_CURRENCY = re.compile(r"[$€£₹]\s?\d")
_URL = re.compile(r"https?://\S+")
# Bare domains ("example.substack.com/p/x") that X turns into a link and weighs as 23. Only common TLDs, so file
# names such as package.json or notes.md stay literal text (the same trade-off Polypost makes).
_BARE_TLDS = ("com|net|org|edu|gov|io|co|ai|app|dev|me|tv|fm|ly|sh|xyz|info|blog|news|site|online|tech|cloud|"
              "page|link|eu|uk|us|ca|de|fr|es|it|nl|pk|in|au|jp|ch|at|ie|se|no|pl|pt")
_BARE_DOMAIN = re.compile(r"(?<![\w@./-])(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+(?:" + _BARE_TLDS +
                          r")\b(?:/[^\s]*[^\s.,!?;:)\]'\"])?", re.I)
_HASHTAG = re.compile(r"(?:^|(?<=\s))#[A-Za-z][A-Za-z0-9_]*")
_STYLED = re.compile("[\U0001D400-\U0001D7FF]")  # mathematical bold/italic letters used as fake formatting
_LABEL_COLON = re.compile(r"(?:^|(?<=[.!?]\s))([A-Z][A-Za-z'’]*(?:\s+[A-Za-z'’]+){0,3}):\s+\S")
_FRONTMATTER = re.compile(r"\A---\n.*?\n---\n", re.S)


# A markdown link with no address, a scheme with nothing after it, or a scheme with one slash.
_BROKEN_LINK = re.compile(r"\[[^\]\n]*\]\(\s*\)|https?://(?=[\s)\]>]|$)|\bhttps?:/(?!/)", re.M)


_REFS = re.compile(r"^#{1,6}\s*(references|sources|bibliography|further reading)\b.*", re.I | re.M)
# Tweet markers: "1/" (alone or followed by text), "**Tweet 1**", "## Tweet 1".
_TWEET_MARK = re.compile(r"^\s*(?:(\d{1,2})/(?=\s)|(?:\*\*|#{1,6}\s*)Tweet\s+(\d{1,2})\b[^\n]*$)", re.M | re.I)


def split_thread(text: str) -> List[str]:
    """Split an X thread written as `1/`, `2/` ... blocks into tweets; one tweet if there are no markers."""
    body = _FRONTMATTER.sub("", text)
    marks = list(_TWEET_MARK.finditer(body))
    if not marks:
        return [body.strip()]
    return [body[m.end():(marks[i + 1].start() if i + 1 < len(marks) else len(body))].strip()
            for i, m in enumerate(marks)]


def _strip_markup(text: str) -> str:
    text = _FRONTMATTER.sub("", text)
    m = _REFS.search(text)
    if m:  # quoted source titles are not the author's prose
        text = text[:m.start()]
    text = re.sub(r"```.*?```", "", text, flags=re.S)
    text = re.sub(r"<!--.*?-->", "", text, flags=re.S)
    return text


def _line_of(text: str, idx: int) -> int:
    return text.count("\n", 0, idx) + 1


def _excerpt(text: str, start: int, end: int) -> str:
    return " ".join(text[max(0, start - 40):end + 40].split())


try:  # the third-party regex module knows grapheme clusters; without it Bluesky falls back to code points
    import regex as _regex
    _GRAPHEME = _regex.compile(r"\X")
except ImportError:  # pragma: no cover
    _GRAPHEME = None


def _x_weight(segment: str) -> int:
    # twitter-text's default config: these ranges weigh 1, everything else (CJK, emoji, joiners) weighs 2.
    # Counted per code point, so a joined emoji sequence comes out a little high: safe for a limit check.
    light = ((0, 4351), (8192, 8205), (8208, 8223), (8242, 8247))
    return sum(1 if any(a <= ord(ch) <= b for a, b in light) else 2 for ch in segment)


def count_chars(text: str, platform: str) -> int:
    """Length the way the platform counts it. X: links (with or without https://) are 23, wide characters 2.
    Mastodon: links are 23. Bluesky: grapheme clusters."""
    t = unicodedata.normalize("NFC", text.strip())
    if platform == "bluesky":  # Bluesky counts user-perceived characters (grapheme clusters)
        return len(_GRAPHEME.findall(t)) if _GRAPHEME else len(t)
    if platform == "mastodon":
        return len(_URL.sub("x" * 23, t))
    if platform != "x":
        return len(t)
    spans = sorted([m.span() for m in _URL.finditer(t)] +
                   [m.span() for m in _BARE_DOMAIN.finditer(t)
                    if not any(a <= m.start() < b for a, b in (u.span() for u in _URL.finditer(t)))])
    n, last = 0, 0
    for a, b in spans:
        if a < last:
            continue
        n += _x_weight(t[last:a]) + 23
        last = b
    return n + _x_weight(t[last:])


def visible_before_fold(text: str, fold: Dict[str, int]) -> str:
    """The part a feed shows before "...more": stops at `lines` visual lines or `chars` characters."""
    lines, col = 0, 0
    t = text.strip()
    for i, ch in enumerate(t):
        if i >= fold.get("chars", 10 ** 6):
            return t[:i]
        if ch == "\n":
            lines, col = lines + 1, 0
            if lines >= fold.get("lines", 10 ** 6):
                return t[:i]
        else:
            col += 1
            if col > fold.get("per_line", 10 ** 6):
                lines, col = lines + 1, 1
                if lines >= fold.get("lines", 10 ** 6):
                    return t[:i]
    return t


def lint_text(text: str, platform: str, cfg: LintConfig, general: bool = False) -> List[Finding]:
    """general=True: a standalone post not tied to an article, so no link is required."""
    out: List[Finding] = []
    body = _strip_markup(text)
    if cfg.empty_post and not body.strip():
        return [Finding("empty", "error", "the post has no text")]
    for rx in cfg.placeholders:
        for m in re.finditer(rx, body, flags=re.M):
            out.append(Finding("placeholder", "error", f"placeholder left in: {m.group()!r}", _line_of(body, m.start()),
                               _excerpt(body, m.start(), m.end())))
    if cfg.broken_links:
        for m in _BROKEN_LINK.finditer(body):
            out.append(Finding("broken-link", "error", "a link has no address or a broken address",
                               _line_of(body, m.start()), _excerpt(body, m.start(), m.end())))
    keep = lambda l: not l.lstrip().startswith(("|", "#", "![", ">", "[", "*")) and not _URL.fullmatch(l.strip())  # noqa: E731
    prose_lines = [(i, l) for i, l in enumerate(body.splitlines(), 1) if l.strip() and keep(l)]
    prose = "\n".join(l if (not l.strip() or keep(l)) else "" for l in body.splitlines())

    if cfg.forbid_em_dash:
        for m in re.finditer("—| -- ", body):
            out.append(Finding("em-dash", "error", "em dash in text", _line_of(body, m.start()), _excerpt(body, m.start(), m.end())))
    if cfg.forbid_emoji:
        for m in _EMOJI.finditer(body):
            out.append(Finding("emoji", "error", f"emoji {m.group()!r}", _line_of(body, m.start()), _excerpt(body, m.start(), m.end())))
    if cfg.forbid_currency_symbols:
        for m in _CURRENCY.finditer(body):
            out.append(Finding("currency-symbol", "error", "currency symbol; use a code such as USD or EUR",
                               _line_of(body, m.start()), _excerpt(body, m.start(), m.end())))
    low = unicodedata.normalize("NFKC", body).lower()
    for phrase in cfg.banned_phrases:
        p = phrase.lower()
        for m in re.finditer(r"(?<![a-z])" + re.escape(p) + r"(?![a-z])", low):
            out.append(Finding("banned-phrase", "error", f"banned: {phrase!r}", _line_of(body, m.start()),
                               _excerpt(body, m.start(), m.end())))
    for phrase in cfg.warn_phrases:
        for m in re.finditer(r"(?<![a-z])" + re.escape(phrase.lower()) + r"(?![a-z])", low):
            out.append(Finding("watch-word", "warn", f"check the sense of {phrase!r}", _line_of(body, m.start()),
                               _excerpt(body, m.start(), m.end())))
    for name, rx in cfg.banned_regex.items():
        sev = "warn" if rx.startswith("warn:") else "error"
        rx = rx[5:] if sev == "warn" else rx
        for m in re.finditer(rx, body, flags=re.I | re.M):
            out.append(Finding(name, sev, f"{name}", _line_of(body, m.start()), _excerpt(body, m.start(), m.end())))

    if cfg.label_colon_frames:
        for ln, line in prose_lines:
            if line.lstrip().startswith(("-", "*", "1", "2", "3", "4", "5", "6", "7", "8", "9")):
                continue  # list items may attach a value with a colon
            for m in _LABEL_COLON.finditer(line):
                if line.rstrip().endswith(":"):
                    continue  # lead-in line before a list
                if _URL.match(line[m.end() - 1:].strip()):
                    continue  # "The full article: <URL>" is a link line, not a frame
                out.append(Finding("label-colon", "warn", "short label then colon; write the full sentence", ln, line.strip()[:120]))
    paragraphs = [p for p in re.split(r"\n\s*\n", prose) if p.strip()]
    _item = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s")
    for p in paragraphs:
        p_prose = "\n".join(l for l in p.splitlines() if not _item.match(l))  # list items may carry colons
        n = len(re.findall(r":(?!//)", p_prose))
        if cfg.max_colons_per_paragraph and n > cfg.max_colons_per_paragraph and not p.rstrip().endswith(":"):
            out.append(Finding("colon-count", "warn", f"{n} colons in one paragraph", 0, p.strip()[:120]))
    openers = [" ".join(p.split()[:2]).lower() for p in paragraphs]
    run = 1
    for a, b in zip(openers, openers[1:]):
        run = run + 1 if a == b and a else 1
        if cfg.repeated_opener_run and run == cfg.repeated_opener_run:
            out.append(Finding("repeated-opener", "warn", f"{run} paragraphs in a row open with {a!r}"))

    post = body.strip()
    if cfg.styled_letters and _STYLED.search(post):
        out.append(Finding("styled-letters", "warn", "Unicode bold/italic letters: screen readers spell them out "
                           "and X counts each as 2; use plain text"))
    cap = cfg.max_hashtags.get(platform)
    if cap is not None:
        tags = _HASHTAG.findall(post)
        if len(tags) > cap:
            out.append(Finding("hashtags", "warn", f"{len(tags)} hashtags; {platform} takes {cap} at most"))
    if platform in cfg.no_clickable_links and _URL.search(post):
        out.append(Finding("dead-link", "warn", f"links in a {platform} caption are not clickable; "
                           "point to the link in bio or a story link instead"))
    fold = cfg.fold.get(platform)
    if fold and post:
        seen = visible_before_fold(post, fold)
        if seen != post and not re.search(r"[.!?…](?:[\"')\]]*)(?:\s|$)|\n", seen):
            out.append(Finding("fold", "warn", f"the opening sentence runs past '...more' (about {len(seen)} "
                               f"characters show on {platform}); finish the first thought before the cut"))

    limit = cfg.char_limits.get(platform)
    tweets = split_thread(text) if platform == "x" else []
    if limit and len(tweets) > 1:
        for k, t in enumerate(tweets, 1):
            n = count_chars(t, "x") + (len(f"\n\n{k}/{len(tweets)}") if cfg.x_thread_numbering else 0)
            if n > limit:
                out.append(Finding("length", "error", f"tweet {k} is {n} characters; limit is {limit} "
                                   f"({n - limit} over)"))
        if cfg.require_link.get(platform) and not general and not _URL.search(body):
            out.append(Finding("missing-link", "error", f"{platform} thread has no link to the article"))
        return out
    if limit:
        n = count_chars(body, platform)
        if n > limit:
            out.append(Finding("length", "error", f"{n} characters; {platform} limit is {limit} ({n - limit} over)"))
    if cfg.require_link.get(platform) and not general and not _URL.search(body):
        out.append(Finding("missing-link", "error", f"{platform} post has no link to the article"))
    return out
