"""Image check: missing images, count, format, file size, dimensions, ratio and alt text against a platform spec."""
import pathlib
import sys

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from content_lint.images import check_images, describe, find_images, ratio  # noqa: E402

PIL = pytest.importorskip("PIL.Image")

INSTAGRAM = {"image": "required", "min_count": 1, "max_count": 10, "formats": ["jpg"], "max_bytes": 8000000,
             "min_width": 1080, "aspect_min": "4:5", "aspect_max": "1.91:1",
             "recommended": [{"use": "feed portrait", "width": 1080, "height": 1350}],
             "alt": {"wanted": True, "max_chars": 1000}}


def img(tmp_path, name, w, h, fmt="JPEG"):
    p = tmp_path / name
    PIL.new("RGB", (w, h), (20, 40, 60)).save(p, fmt)
    return p


def rules(findings):
    return sorted(f.rule for f in findings)


def test_ratio_parses_common_forms():
    assert ratio("4:5") == 0.8 and ratio("1.91:1") == 1.91 and ratio(None) is None and ratio("16:9") == 16 / 9


def test_required_image_missing_warns_with_a_size_hint():
    f = check_images([], "instagram", INSTAGRAM)
    assert rules(f) == ["image-missing"] and f[0].severity == "warn" and "1080 x 1350" in f[0].message


def test_optional_platform_without_image_is_quiet():
    assert check_images([], "x", {"image": "optional", "max_count": 4}) == []


def test_good_image_passes(tmp_path):
    p = img(tmp_path, "a.jpg", 1080, 1350)
    assert check_images([{"src": "a.jpg", "alt": "A wind turbine at dusk.", "path": str(p)}], "instagram", INSTAGRAM) == []


def test_format_ratio_width_and_alt_are_reported(tmp_path):
    p = img(tmp_path, "wide.png", 900, 300, "PNG")
    f = check_images([{"src": "wide.png", "alt": "", "path": str(p)}], "instagram", INSTAGRAM)
    assert rules(f) == ["image-alt", "image-aspect", "image-dimensions", "image-format"]


def test_file_size_and_count(tmp_path):
    p = img(tmp_path, "a.jpg", 1080, 1080)
    spec = {**INSTAGRAM, "max_bytes": 10, "max_count": 1}
    ims = [{"src": "a.jpg", "alt": "x", "path": str(p)}] * 2
    assert rules(check_images(ims, "instagram", spec)) == ["image-count", "image-size", "image-size"]


def test_alt_text_too_long():
    spec = {"image": "optional", "alt": {"wanted": True, "max_chars": 10}}
    f = check_images([{"src": "https://example.org/a.png", "alt": "x" * 11, "path": None}], "x", spec)
    assert rules(f) == ["image-alt"] and "11 characters" in f[0].message


def test_severity_error_and_off():
    assert check_images([], "instagram", {**INSTAGRAM, "check": "error"})[0].severity == "error"
    assert check_images([], "instagram", {**INSTAGRAM, "check": "off"}) == []


def test_find_images_reads_markdown_and_html_and_resolves_local_files(tmp_path):
    img(tmp_path, "one.jpg", 10, 10)
    text = ("---\ntitle: t\n---\nHello ![A chart of costs](one.jpg)\n<!-- ![skip](no.png) -->\n"
            '<img src="https://example.org/b.png" alt="Remote">\n')
    got = find_images(text, [tmp_path])
    assert [(g["src"], g["alt"], bool(g["path"])) for g in got] == [("one.jpg", "A chart of costs", True),
                                                                    ("https://example.org/b.png", "Remote", False)]


def test_describe_names_size_ratio_and_alt():
    s = describe("instagram", INSTAGRAM)
    assert s.startswith("An image is required on instagram") and "1080 x 1350" in s and "1,000 characters" in s


def test_image_findings_reads_spec_from_settings_and_attached_files(tmp_path):
    from content_lint.images import image_findings
    p = img(tmp_path, "a.jpg", 1080, 1350)
    settings = {"platforms": {"instagram": {"images": INSTAGRAM}, "x": {}}}
    assert rules(image_findings("Caption only.", "instagram", settings)) == ["image-missing"]
    assert image_findings("Caption.", "instagram", settings, attached=[{"path": str(p), "alt": "Slide one."}]) == []
    assert image_findings("No spec here.", "x", settings) == []
