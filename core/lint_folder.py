"""Run the draft checker over posts in a content folder. Usage: python core/lint_folder.py <store root> <glob>"""
import collections
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "shared"))
from content_lint import lint_text, load_config  # noqa: E402
from content_lint.images import image_findings  # noqa: E402
import cf_config  # noqa: E402

PLAT = {"medium": "medium", "substack": "substack", "newsletter": "linkedin_newsletter", "linkedin": "linkedin",
        "page": "linkedin_page", "linkedin-page": "linkedin_page",  # <topic>/linkedin/page/ or <topic>/linkedin-page/
        "twitter": "x", "instagram": "instagram", "facebook": "facebook"}

store, pattern = pathlib.Path(sys.argv[1]), sys.argv[2]
cfg = load_config(store)
settings = cf_config.load()
total = collections.Counter()
for f in sorted(store.glob(pattern)):
    parts = f.relative_to(store).parts
    plat = PLAT.get(parts[-3], PLAT.get(parts[1], "medium"))
    text = f.read_text(encoding="utf-8")
    fs = lint_text(text, plat, cfg) + image_findings(text, plat, settings, [f.parent, store])
    total.update(x.rule for x in fs)
    print(f"{f.relative_to(store)} [{plat}] {len(fs)}")
    for x in fs[:int(sys.argv[3]) if len(sys.argv) > 3 else 6]:
        print(f"   {x.severity:5} {x.rule:16} L{x.line:<4} {x.excerpt[:110]}")
print("totals:", dict(total))
