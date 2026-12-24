"""Statistics for Insights and Home: descriptive, trend, comparison, forecast and when-to-post, said in plain words.

The model's advice stays beside them; these numbers come from plain code, the same every time, and each sentence says
how many posts it rests on and says so when they are too few.

numpy and scipy are not in core/requirements.txt, so the few tests needed are written here by hand: quantiles
(linear, as R's type 7), a bootstrap interval for the median, Mann-Kendall with Sen's slope and its rank interval
(Gilbert 1987), Mann-Whitney U with the rank-biserial correlation, Kruskal-Wallis with epsilon squared, and a
distribution-free prediction range from order statistics. Normal approximations with tie corrections throughout; the
tests check them against scipy where it happens to be installed.
"""
from __future__ import annotations

import datetime as dt
import math
import random
from collections import defaultdict
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

# ---------------------------------------------------------------- basic pieces


def quantile(xs: Sequence[float], q: float) -> Optional[float]:
    v = sorted(xs)
    if not v:
        return None
    h = (len(v) - 1) * q
    lo = math.floor(h)
    return v[lo] + (h - lo) * (v[min(lo + 1, len(v) - 1)] - v[lo])


def median(xs: Sequence[float]) -> Optional[float]:
    return quantile(xs, 0.5)


def bootstrap_median(xs: Sequence[float], level: float = 0.95, n: int = 1000, seed: int = 7) -> Tuple[Optional[float], Optional[float]]:
    """Percentile interval of the median from `n` resamples; a fixed seed, so the page shows the same range each time."""
    if len(xs) < 3:
        return None, None
    rnd, k = random.Random(seed), len(xs)
    meds = sorted(median([xs[rnd.randrange(k)] for _ in range(k)]) for _ in range(n))
    a = (1 - level) / 2
    return quantile(meds, a), quantile(meds, 1 - a)


def norm_sf(z: float) -> float:
    return 0.5 * math.erfc(z / math.sqrt(2))


def norm_ppf(p: float) -> float:
    lo, hi = -10.0, 10.0
    for _ in range(100):
        mid = (lo + hi) / 2
        if 1 - norm_sf(mid) < p:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


def _gammaincc(a: float, x: float) -> float:
    """Regularised upper incomplete gamma Q(a, x), by series below a + 1 and a continued fraction above."""
    if x <= 0:
        return 1.0
    gln = math.lgamma(a)
    if x < a + 1:
        ap, s, d = a, 1.0 / a, 1.0 / a
        for _ in range(500):
            ap += 1
            d *= x / ap
            s += d
            if abs(d) < abs(s) * 1e-14:
                break
        return 1 - s * math.exp(-x + a * math.log(x) - gln)
    b, c, d = x + 1 - a, 1e300, 1 / (x + 1 - a)
    h = d
    for i in range(1, 500):
        an = -i * (i - a)
        b += 2
        d = an * d + b
        d = 1e-300 if abs(d) < 1e-300 else d
        c = b + an / c
        c = 1e-300 if abs(c) < 1e-300 else c
        d = 1 / d
        h *= d * c
        if abs(d * c - 1) < 1e-14:
            break
    return math.exp(-x + a * math.log(x) - gln) * h


def chi2_sf(x: float, df: int) -> float:
    return _gammaincc(df / 2, x / 2)


def ranks(xs: Sequence[float]) -> List[float]:
    """Average ranks from 1, ties sharing the mean of their places."""
    order = sorted(range(len(xs)), key=lambda i: xs[i])
    r = [0.0] * len(xs)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and xs[order[j + 1]] == xs[order[i]]:
            j += 1
        for k in range(i, j + 1):
            r[order[k]] = (i + j) / 2 + 1
        i = j + 1
    return r


def _ties(xs: Iterable[float]) -> List[int]:
    c: Dict[float, int] = defaultdict(int)
    for x in xs:
        c[x] += 1
    return [t for t in c.values() if t > 1]


# ---------------------------------------------------------------- tests

def mann_kendall(ys: Sequence[float]) -> Dict[str, Any]:
    """Monotonic trend in a series taken in time order. Two-sided p from the normal approximation, ties corrected."""
    n = len(ys)
    s = sum((ys[j] > ys[i]) - (ys[j] < ys[i]) for i in range(n) for j in range(i + 1, n))
    var = (n * (n - 1) * (2 * n + 5) - sum(t * (t - 1) * (2 * t + 5) for t in _ties(ys))) / 18
    z = 0.0 if var <= 0 or s == 0 else (s - 1 if s > 0 else s + 1) / math.sqrt(var)
    return {"n": n, "s": s, "var": var, "z": z, "p": 2 * norm_sf(abs(z)) if var > 0 else 1.0,
            "tau": s / (n * (n - 1) / 2) if n > 1 else 0.0}


def sen_slope(xs: Sequence[float], ys: Sequence[float], level: float = 0.95) -> Dict[str, Optional[float]]:
    """Median of pairwise slopes, with Gilbert's (1987) rank interval from the Mann-Kendall variance."""
    sl = sorted((ys[j] - ys[i]) / (xs[j] - xs[i]) for i in range(len(xs)) for j in range(i + 1, len(xs)) if xs[j] != xs[i])
    if not sl:
        return {"slope": None, "low": None, "high": None}
    var = mann_kendall(ys)["var"]
    c = norm_ppf(1 - (1 - level) / 2) * math.sqrt(max(var, 0))
    m1, m2 = (len(sl) - c) / 2, (len(sl) + c) / 2 + 1

    def at(rank1: float) -> float:  # 1-based rank, interpolated, clipped to the list
        h = min(max(rank1 - 1, 0), len(sl) - 1)
        lo = math.floor(h)
        return sl[lo] + (h - lo) * (sl[min(lo + 1, len(sl) - 1)] - sl[lo])

    return {"slope": median(sl), "low": at(m1), "high": at(m2)}


def mann_whitney(a: Sequence[float], b: Sequence[float]) -> Dict[str, Any]:
    """Two-sided U test, normal approximation with ties and continuity corrected; r > 0 means `a` tends higher."""
    n1, n2 = len(a), len(b)
    r = ranks(list(a) + list(b))
    u1 = sum(r[:n1]) - n1 * (n1 + 1) / 2
    n = n1 + n2
    sigma = math.sqrt(n1 * n2 / 12 * ((n + 1) - sum(t ** 3 - t for t in _ties(list(a) + list(b))) / (n * (n - 1))))
    mu = n1 * n2 / 2
    z = 0.0 if sigma == 0 else (u1 - mu - math.copysign(0.5, u1 - mu)) / sigma if u1 != mu else 0.0
    return {"u": u1, "z": z, "p": 2 * norm_sf(abs(z)) if sigma else 1.0, "r": 2 * u1 / (n1 * n2) - 1}


def kruskal(groups: Sequence[Sequence[float]]) -> Dict[str, Any]:
    """Kruskal-Wallis H with the tie correction; epsilon squared as the effect size."""
    allv = [x for g in groups for x in g]
    n = len(allv)
    r = ranks(allv)
    h, i = 0.0, 0
    for g in groups:
        h += sum(r[i:i + len(g)]) ** 2 / len(g)
        i += len(g)
    h = 12 / (n * (n + 1)) * h - 3 * (n + 1)
    corr = 1 - sum(t ** 3 - t for t in _ties(allv)) / (n ** 3 - n) if n > 1 else 1
    h = h / corr if corr > 0 else 0.0
    df = len(groups) - 1
    return {"h": h, "df": df, "p": chi2_sf(h, df) if df > 0 else 1.0, "epsilon2": h / (n - 1) if n > 1 else 0.0}


def prediction_range(xs: Sequence[float], coverage: float = 0.8) -> Dict[str, Any]:
    """Where the next value will likely fall, without assuming a shape: for n past values the chance that the next lies
    between the i-th lowest and the i-th highest is (n + 1 - 2i) / (n + 1). The widest i that reaches `coverage` is used,
    and the chance actually reached is returned with it."""
    v, n = sorted(xs), len(xs)
    if n < 2:
        return {"n": n, "low": None, "high": None, "coverage": None}
    i = 1
    while (n + 1 - 2 * (i + 1)) / (n + 1) >= coverage and i + 1 <= n - i:
        i += 1
    return {"n": n, "low": v[i - 1], "high": v[n - i], "coverage": (n + 1 - 2 * i) / (n + 1), "typical": median(v)}


# ---------------------------------------------------------------- words

def _p(p: float) -> str:
    return "p < 0.001" if p < 0.001 else f"p = {p:.3f}" if p < 0.01 else f"p = {p:.2f}"


def _num(x: Optional[float]) -> str:
    if x is None:
        return "?"
    if abs(x) >= 100:
        return f"{x:,.0f}"
    return f"{x:,.1f}".rstrip("0").rstrip(".") if abs(x) >= 1 else f"{x:.2g}"


def _pct(x: Optional[float]) -> str:
    return "?" if x is None else f"{x * 100:.1f}%"


def size_word(kind: str, v: float) -> str:
    """Rough bands: rank-biserial r after Cohen's 0.1, 0.3, 0.5; epsilon squared after Tomczak and Tomczak (2014)."""
    cut = (0.1, 0.3, 0.5) if kind == "r" else (0.01, 0.08, 0.26)
    v = abs(v)
    return "negligible" if v < cut[0] else "small" if v < cut[1] else "medium" if v < cut[2] else "large"


# ---------------------------------------------------------------- the analysis

DEFAULTS = {"min_group": 5, "min_trend": 8, "min_forecast": 5, "alpha": 0.05, "bootstrap": 1000, "coverage": 0.8,
            "forecast_recent": 30, "length_buckets": [50, 150, 300, 800, 2000], "max_points": 300}
WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
HOURS = ((0, 6, "night (0 to 6)"), (6, 9, "early morning (6 to 9)"), (9, 12, "morning (9 to 12)"), (12, 15, "early afternoon (12 to 15)"),
         (15, 18, "late afternoon (15 to 18)"), (18, 21, "evening (18 to 21)"), (21, 24, "late evening (21 to 24)"))


def engaged(r: Dict[str, Any]) -> Optional[int]:
    """Reactions, comments and reposts (shares where a platform counts no reposts), as Home adds them up."""
    parts = [r.get("reactions"), r.get("comments"), r.get("reposts") if r.get("reposts") is not None else r.get("shares")]
    return None if all(p is None for p in parts) else sum(p or 0 for p in parts)


def main_metric(rows: List[Dict[str, Any]]) -> str:
    """The reach number this platform reports most: impressions, else views, else what people did."""
    have = {f: sum(1 for r in rows if r.get(f) is not None) for f in ("impressions", "views")}
    best = max(have, key=lambda f: (have[f], f == "impressions"))
    return best if have[best] else "engaged"


def value(r: Dict[str, Any], metric: str) -> Optional[float]:
    return engaged(r) if metric == "engaged" else r.get(metric)


def rate(r: Dict[str, Any], metric: str) -> Optional[float]:
    d = r.get(metric) if metric != "engaged" else None
    e = engaged(r)
    return e / d if d and e is not None else None


def _when(r: Dict[str, Any]) -> Optional[dt.datetime]:
    try:
        t = dt.datetime.fromisoformat(str(r.get("published_at")).replace("Z", "+00:00"))
    except ValueError:
        return None
    return t if t.tzinfo else t.replace(tzinfo=dt.timezone.utc)


def _describe(xs: List[float], o: Dict[str, Any]) -> Dict[str, Any]:
    lo, hi = bootstrap_median(xs, n=int(o["bootstrap"])) if len(xs) >= 3 else (None, None)
    return {"n": len(xs), "median": median(xs), "q1": quantile(xs, 0.25), "q3": quantile(xs, 0.75), "ci_low": lo, "ci_high": hi,
            "min": min(xs) if xs else None, "max": max(xs) if xs else None}


def _trend(points: List[Tuple[dt.datetime, float]], o: Dict[str, Any], unit: str) -> Dict[str, Any]:
    points = sorted(points)
    n = len(points)
    out: Dict[str, Any] = {"n": n}
    if n < int(o["min_trend"]):
        out["words"] = f"Too few posts ({n}) to tell a trend; {o['min_trend']} or more are needed."
        out["verdict"] = "too_few"
        return out
    t0 = points[0][0]
    xs = [(t - t0).total_seconds() / 86400 for t, _ in points]
    ys = [v for _, v in points]
    mk, sen = mann_kendall(ys), sen_slope(xs, ys)
    month = {k: (v * 30 if v is not None else None) for k, v in sen.items()}
    out.update(p=mk["p"], tau=mk["tau"], slope_per_30d=month["slope"], low=month["low"], high=month["high"])
    a = float(o["alpha"])
    rng = f"about {month['slope']:+,.0f} {unit} per post per month (95% range {month['low']:+,.0f} to {month['high']:+,.0f})" \
        if month["slope"] is not None else ""
    if mk["p"] < a:
        out["verdict"] = "rising" if mk["s"] > 0 else "falling"
        out["words"] = f"{out['verdict'].capitalize()}, likely not chance ({_p(mk['p'])}, {n} posts): {rng}."
    elif mk["p"] < 2 * a:
        out["verdict"] = "maybe_" + ("rising" if mk["s"] > 0 else "falling")
        out["words"] = f"Perhaps {'rising' if mk['s'] > 0 else 'falling'}, but it could still be chance ({_p(mk['p'])}, {n} posts)."
    else:
        out["verdict"] = "flat"
        out["words"] = f"No clear trend; the ups and downs look like chance ({_p(mk['p'])}, {n} posts)."
    return out


def _compare(groups: Dict[str, List[float]], o: Dict[str, Any], what: str, label=lambda k: k, fmt=_num) -> Dict[str, Any]:
    m = int(o["min_group"])
    keep = {k: v for k, v in groups.items() if len(v) >= m}
    left = sorted(k for k, v in groups.items() if 0 < len(v) < m)
    out: Dict[str, Any] = {"groups": [{"group": k, "n": len(v), "median": median(v)} for k, v in sorted(groups.items(), key=lambda kv: -(median(kv[1]) or 0)) if v],
                           "left_out": left, "min_group": m}
    if len(keep) < 2:
        out.update(verdict="too_few", words=f"Too few posts to compare {what}; each group needs {m} or more." +
                   (f" Left out for now: {', '.join(label(x) for x in left)}." if left else ""))
        return out
    best = max(keep, key=lambda k: median(keep[k]) or 0)
    if len(keep) == 2:
        a, b = list(keep)
        t = mann_whitney(keep[a], keep[b])
        out.update(test="Mann-Whitney U", p=t["p"], effect=t["r"], effect_name="rank-biserial r", size=size_word("r", t["r"]))
    else:
        t = kruskal(list(keep.values()))
        out.update(test="Kruskal-Wallis", p=t["p"], effect=t["epsilon2"], effect_name="epsilon squared", size=size_word("e", t["epsilon2"]))
    out["best"] = best
    if out["p"] < float(o["alpha"]):
        out["verdict"] = "differs"
        out["words"] = (f"{what.capitalize()} differs more than chance would give ({_p(out['p'])}); the difference is {out['size']}. "
                        f"Highest median: {label(best)}, {fmt(median(keep[best]))} ({len(keep[best])} posts).")
    else:
        out["verdict"] = "no_difference"
        out["words"] = f"No difference in {what} that these posts can show ({_p(out['p'])}, {sum(len(v) for v in keep.values())} posts)."
    if left:
        out["words"] += f" Left out, too few posts: {', '.join(label(x) for x in left)}."
    return out


def _bucket_len(words: Optional[int], edges: List[int]) -> Optional[str]:
    if words is None:
        return None
    lo = 0
    for e in edges:
        if words < e:
            return f"{lo:,} to {e - 1:,} words" if lo else f"under {e:,} words"
        lo = e
    return f"{lo:,} words or more"


def _best_slot(groups: Dict[str, List[float]], o: Dict[str, Any], what: str, one: str) -> Dict[str, Any]:
    """Prescriptive, and only where the data supports it: a slot is named best when its posts did better than the others
    by more than chance (Kruskal-Wallis over the slots with enough posts) and it holds enough posts itself."""
    c = _compare(groups, o, what, fmt=lambda x: f"{x:.2f} times typical")
    c["supported"] = c.get("verdict") == "differs"
    if c.get("verdict") == "differs":
        b = c["best"]
        c["words"] = (f"{b[0].upper() + b[1:]} did best: {median(groups[b]):.2f} times the typical post of its platform "
                      f"(median of {len(groups[b])} posts). The differences between {what} are unlikely to be chance ({_p(c['p'])}).")
    elif c.get("verdict") == "no_difference":
        c["words"] = f"No {one} stands out yet ({_p(c['p'])}); post when it suits you and check again later."
    return c


def analyse(rows: List[Dict[str, Any]], opts: Optional[Dict[str, Any]] = None, tz: Optional[dt.tzinfo] = None,
            words_of: Optional[Dict[str, int]] = None) -> Dict[str, Any]:
    """Everything the Statistics view shows, from posts_with_numbers() rows that have a reading."""
    o = {**DEFAULTS, **(opts or {})}
    tz = tz or dt.timezone.utc
    rows = [r for r in rows if r.get("read_at")]
    by_p: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for r in rows:
        by_p[r["platform"]].append(r)
    platforms, rates, typical = [], {}, {}
    for p, rs in sorted(by_p.items(), key=lambda kv: -len(kv[1])):
        metric = main_metric(rs)
        vals = [v for r in rs if (v := value(r, metric)) is not None]
        rt = [x for r in rs if (x := rate(r, metric)) is not None]
        rates[p] = rt
        typical[p] = (metric, median(vals) or 0)
        pts = [(w, v) for r in rs if (w := _when(r)) and (v := value(r, metric)) is not None]
        d = _describe(vals, o)
        trend = _trend(pts, o, metric if metric != "engaged" else "reactions, comments and reposts")
        name = metric if metric != "engaged" else "reactions, comments and reposts"
        words = f"{len(vals)} posts. Typical post: {_num(d['median'])} {name}"
        if len(vals) >= 4:
            words += f" (half of them between {_num(d['q1'])} and {_num(d['q3'])}"
            words += f"; the typical value is likely {_num(d['ci_low'])} to {_num(d['ci_high'])})" if d["ci_low"] is not None else ")"
        words += "." + (" Too few posts to say much yet." if len(vals) < int(o["min_group"]) else "")
        platforms.append({"platform": p, "metric": metric, **d, "words": words,
                          "rate": {"n": len(rt), "median": median(rt), "q1": quantile(rt, 0.25), "q3": quantile(rt, 0.75)},
                          "values": vals[: int(o["max_points"])],
                          "points": [{"at": w.isoformat(), "value": v} for w, v in sorted(pts)][-int(o["max_points"]):],
                          "trend": trend})

    def score(r) -> Optional[float]:
        metric, t = typical.get(r["platform"], ("engaged", 0))
        v = value(r, metric)
        return v / t if v is not None and t else None

    # per topic, on the score relative to each platform's typical post, so topics on different platforms compare
    by_t: Dict[str, List[float]] = defaultdict(list)
    titles: Dict[str, str] = {}
    for r in rows:
        if r.get("topic") and r["topic"] != "general-posts" and (s := score(r)) is not None:
            by_t[r["topic"]].append(s)
            titles[r["topic"]] = r.get("topic_title") or r["topic"]
    topics = sorted(({"topic": k, "title": titles[k], "n": len(v), "median": median(v), "q1": quantile(v, 0.25), "q3": quantile(v, 0.75)}
                     for k, v in by_t.items() if len(v) >= 2), key=lambda x: -(x["median"] or 0))
    for t in topics:
        t["words"] = f"{t['median']:.2f} times the typical post of its platform (median of {t['n']} posts)."

    # comparisons
    comparisons = {"platforms": _compare({p: v for p, v in rates.items() if v}, o, "engagement rate between platforms", fmt=_pct)}
    comparisons["platforms"]["metric"] = "engagement rate"
    kinds = []
    for p, rs in by_p.items():
        metric = typical[p][0]
        g: Dict[str, List[float]] = defaultdict(list)
        for r in rs:
            if (v := value(r, metric)) is not None:
                g[r.get("kind") or "post"].append(v)
        if len(g) >= 2:
            kinds.append({"platform": p, "metric": metric, **_compare(g, o, f"{metric if metric != 'engaged' else 'engagement'} between kinds of post")})
    comparisons["kinds"] = kinds

    # forecast: where a new post of this platform and kind will likely land
    forecasts = []
    for p, rs in by_p.items():
        metric = typical[p][0]
        g2: Dict[str, List[Tuple[dt.datetime, float]]] = defaultdict(list)
        for r in rs:
            if (v := value(r, metric)) is not None:
                g2[r.get("kind") or "post"].append((_when(r) or dt.datetime.min.replace(tzinfo=dt.timezone.utc), v))
        for kind, pts in g2.items():
            recent = [v for _, v in sorted(pts)][-int(o["forecast_recent"]):]
            f = {"platform": p, "kind": kind, "metric": metric, **prediction_range(recent, float(o["coverage"]))}
            name = metric if metric != "engaged" else "reactions, comments and reposts"
            if len(recent) < int(o["min_forecast"]):
                f["words"] = f"Too few past {kind}s ({len(recent)}) for a range; {o['min_forecast']} or more are needed."
            else:
                f["words"] = (f"A new {kind} will most likely get between {_num(f['low'])} and {_num(f['high'])} {name} "
                              f"(about {round(f['coverage'] * 100)} in 100, from the last {len(recent)}). It assumes the next posts are like these.")
            forecasts.append(f)

    # when and how long: on the score relative to the platform's typical post
    days: Dict[str, List[float]] = defaultdict(list)
    hours: Dict[str, List[float]] = defaultdict(list)
    lengths: Dict[str, List[float]] = defaultdict(list)
    no_time = 0
    for r in rows:
        s, w = score(r), _when(r)
        if s is None or w is None:
            continue
        local = w.astimezone(tz)
        days[WEEKDAYS[local.weekday()]].append(s)
        if w.hour == 0 and w.minute == 0 and w.second == 0:
            no_time += 1  # a date without a time, as imported: no hour to learn from
        else:
            hours[next(lbl for a, b, lbl in HOURS if a <= local.hour < b)].append(s)
        if words_of and r.get("item_id") in words_of:
            if (b := _bucket_len(words_of[r["item_id"]], list(o["length_buckets"]))):
                lengths[b].append(s)
    when = {"weekday": _best_slot(days, o, "weekdays", "weekday"), "hour": _best_slot(hours, o, "times of day", "time of day"),
            "length": _best_slot(lengths, o, "lengths", "length")}
    when["hour"]["no_time"] = no_time
    if no_time:
        when["hour"]["words"] += f" {no_time} posts carry a date but no time and are left out of this one."
    when["timezone"] = str(tz)

    # the few sentences Home and the Insights overview show: only trends and findings the data supports
    headline = [{"platform": p["platform"], "words": p["trend"]["words"]} for p in platforms if p["trend"].get("verdict") in ("rising", "falling")]
    headline += [{"platform": None, "words": x["words"]} for x in (comparisons["platforms"], when["weekday"], when["hour"], when["length"])
                 if x.get("verdict") == "differs"]
    return {"posts": len(rows), "platforms": platforms, "topics": topics, "comparisons": comparisons, "forecasts": forecasts,
            "when": when, "headline": headline, "options": {k: o[k] for k in DEFAULTS}}
