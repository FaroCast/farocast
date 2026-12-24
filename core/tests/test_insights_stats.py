"""Statistics for Insights (core/studio_api/stats.py): the hand-written tests against scipy where it is installed, and
the plain-word findings, which must say when the posts are too few or nothing stands out. No network, no model.

Run: python -m pytest core/tests/test_insights_stats.py
"""
from __future__ import annotations

import datetime as dt
import os
import pathlib
import random
import sys
import tempfile

import pytest

if "studio_api.app" not in sys.modules:
    _TMP = pathlib.Path(tempfile.mkdtemp(prefix="farocast-stats-test-"))
    os.environ["FAROCAST_HOME"] = str(_TMP / "home")
    os.environ["FAROCAST_CONFIG"] = str(_TMP / "config.yaml")
    (_TMP / "config.yaml").write_text(f'workspace:\n  root: "{_TMP / "ws"}"\n')

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "core"), str(ROOT / "shared")]

from studio_api import stats as S  # noqa: E402

# Reference values from scipy 1.18.1 (mannwhitneyu asymptotic with continuity, kruskal, chi2.sf, theilslopes),
# computed 2026-12-24 in a scratch environment, so the hand-written tests are checked even where scipy is absent.
A = [3, 5, 8, 8, 10, 12, 15, 21, 21, 30]
B = [1, 2, 2, 4, 6, 7, 7, 9]
C3 = [11, 14, 18, 25, 25, 40]


def test_quantiles_match_the_linear_rule():
    assert S.median([1, 2, 3, 4]) == 2.5
    assert S.quantile([1, 2, 3, 4, 5], 0.25) == 2
    assert S.quantile([], 0.5) is None


def test_ranks_share_ties():
    assert S.ranks([10, 20, 20, 30]) == [1, 2.5, 2.5, 4]


def test_mann_whitney_matches_scipy():
    ours = S.mann_whitney(A, B)
    assert ours["u"] == 69.0
    assert ours["p"] == pytest.approx(0.01116364287422758, rel=1e-9)
    assert ours["r"] > 0  # A tends higher


def test_kruskal_matches_scipy():
    ours = S.kruskal([A, B, C3])
    assert ours["h"] == pytest.approx(12.721488743645603, rel=1e-12)
    assert ours["p"] == pytest.approx(0.001728079898998593, rel=1e-9)


def test_chi2_and_normal_tails_match_scipy():
    ref = {(0.5, 1): 0.47950012218695337, (3.2, 2): 0.2018965179946554, (7.9, 3): 0.04812425184416017,
           (20.0, 5): 0.0012497305630313773, (55.0, 30): 0.0035499270232008744}
    for (x, k), v in ref.items():
        assert S.chi2_sf(x, k) == pytest.approx(v, rel=1e-9)
    assert S.norm_ppf(0.975) == pytest.approx(1.959964, abs=1e-5)


def test_sen_slope_matches_scipy():
    xs = list(range(12))
    rnd = random.Random(3)
    ys = [2 * x + rnd.uniform(-4, 4) for x in xs]
    ours = S.sen_slope(xs, ys)
    assert ours["slope"] == pytest.approx(2.1958558337969083)
    # scipy rounds the interval's ranks a little differently; the bounds agree within two per cent here
    assert ours["low"] == pytest.approx(1.6744283303223497, rel=0.02)
    assert ours["high"] == pytest.approx(2.5897679186448594, rel=0.02)


def test_mann_kendall_sees_a_clear_rise_and_not_noise():
    assert S.mann_kendall(list(range(15)))["p"] < 0.001
    rnd = random.Random(1)
    assert S.mann_kendall([rnd.random() for _ in range(15)])["p"] > 0.05


def test_prediction_range_states_its_real_chance():
    f = S.prediction_range(list(range(1, 20)), 0.8)  # n = 19: i = 2 gives 16 in 20
    assert (f["low"], f["high"], f["coverage"]) == (2, 18, 0.8)
    small = S.prediction_range([5, 9, 12], 0.8)  # three values cannot reach 80 in 100: says what they reach
    assert small["coverage"] == pytest.approx(0.5)


def test_bootstrap_interval_holds_the_median_and_repeats():
    xs = [3, 7, 8, 9, 10, 12, 13, 40]
    lo, hi = S.bootstrap_median(xs)
    assert lo <= S.median(xs) <= hi
    assert S.bootstrap_median(xs) == (lo, hi)


# ---------------------------------------------------------------- the analysis in words

def _row(platform, day, impressions=None, views=None, reactions=0, comments=0, reposts=0, kind="post", topic=None, hour=9, item=None):
    t = dt.datetime(2026, 9, 1, hour, 0, tzinfo=dt.timezone.utc) + dt.timedelta(days=day)
    return {"platform": platform, "published_at": t.isoformat(), "read_at": t.isoformat(), "impressions": impressions, "views": views,
            "reactions": reactions, "comments": comments, "reposts": reposts, "shares": None, "kind": kind, "topic": topic,
            "topic_title": topic, "item_id": item}


def test_too_few_posts_are_said_to_be_too_few():
    rows = [_row("linkedin", d, impressions=100 + d) for d in range(3)]
    out = S.analyse(rows)
    p = out["platforms"][0]
    assert p["trend"]["verdict"] == "too_few" and "Too few" in p["trend"]["words"]
    assert "Too few posts to say much yet" in p["words"]
    assert out["comparisons"]["platforms"]["verdict"] == "too_few"
    assert out["when"]["weekday"]["supported"] is False
    assert out["headline"] == []
    f = out["forecasts"][0]
    assert f["words"].startswith("Too few")


def test_a_rising_platform_is_called_rising_with_its_slope():
    rows = [_row("linkedin", d * 7, impressions=200 + 50 * d + (d % 3) * 10, reactions=5) for d in range(14)]
    out = S.analyse(rows)
    t = out["platforms"][0]["trend"]
    assert t["verdict"] == "rising" and "likely not chance" in t["words"] and t["slope_per_30d"] > 0
    assert out["headline"][0]["platform"] == "linkedin"


def test_video_platforms_use_views_and_compare_rates():
    rnd = random.Random(5)
    rows = [_row("youtube", d, views=1000 + rnd.randint(0, 200), reactions=rnd.randint(80, 120)) for d in range(12)]
    rows += [_row("linkedin", d, impressions=1000 + rnd.randint(0, 200), reactions=rnd.randint(5, 15)) for d in range(12)]
    out = S.analyse(rows)
    metrics = {p["platform"]: p["metric"] for p in out["platforms"]}
    assert metrics == {"youtube": "views", "linkedin": "impressions"}
    cmp = out["comparisons"]["platforms"]
    assert cmp["verdict"] == "differs" and cmp["test"] == "Mann-Whitney U" and cmp["size"] == "large"


def test_forecast_gives_a_range_not_a_point():
    rows = [_row("x", d, impressions=v) for d, v in enumerate([120, 90, 300, 150, 110, 180, 95, 210, 130, 160])]
    f = S.analyse(rows)["forecasts"][0]
    assert f["low"] < f["typical"] < f["high"] and "in 100" in f["words"]


def test_best_weekday_only_when_supported_and_dates_without_time_are_left_out_of_hours():
    rows = []
    for w in range(8):  # Tuesdays do far better than Fridays, eight of each
        rows.append(_row("linkedin", 7 * w, impressions=1000 + w))      # 2026-09-01 is a Tuesday
        rows.append(_row("linkedin", 7 * w + 3, impressions=200 + w, hour=0))  # Fridays, imported without a time
    out = S.analyse(rows)
    wd = out["when"]["weekday"]
    assert wd["supported"] and wd["best"] == "Tuesday" and "8 posts" in wd["words"]
    assert out["when"]["hour"]["no_time"] == 8 and "no time" in out["when"]["hour"]["words"]


def test_length_buckets_use_word_counts():
    rows, words = [], {}
    for i in range(12):
        rows.append(_row("substack", i, views=500 if i % 2 else 100, item=f"i{i}"))
        words[f"i{i}"] = 1200 if i % 2 else 100
    ln = S.analyse(rows, words_of=words)["when"]["length"]
    assert ln["supported"] and ln["best"] == "800 to 1,999 words"


def test_stats_endpoint_answers(monkeypatch):
    from fastapi.testclient import TestClient
    from studio_api import app as App
    from studio_api import insights as I
    rows = [{**_row("linkedin", d * 7, impressions=200 + 40 * d), "id": str(d), "url": "u", "title": "t", "topic": None} for d in range(10)]
    monkeypatch.setattr(I, "posts_with_numbers", lambda limit=None: rows)
    r = TestClient(App.app).get("/api/insights/stats")
    assert r.status_code == 200, r.text
    assert r.json()["platforms"][0]["trend"]["verdict"] == "rising"


def test_bluesky_and_mastodon_are_measured_by_what_people_did_and_video_hosts_by_views():
    rows = [_row("bluesky", d, reactions=10 + d, comments=1, reposts=2) for d in range(10)]
    rows += [_row("mastodon", d, reactions=3 + d % 3, comments=1) for d in range(6)]
    rows += [_row("youtube", d, views=200 + 10 * d, reactions=5) for d in range(6)]
    out = S.analyse(rows)
    by = {p["platform"]: p for p in out["platforms"]}
    assert by["bluesky"]["metric"] == "engaged" and by["mastodon"]["metric"] == "engaged"
    assert by["youtube"]["metric"] == "views"
    assert by["bluesky"]["trend"]["verdict"] == "rising"  # ten posts, each a little better than the one before
