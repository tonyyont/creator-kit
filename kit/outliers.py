"""Same-creator log-view outlier detection, 1:1 median control pairing, and baseline stats."""
from __future__ import annotations

import json
import math
import random
import sqlite3
import statistics
import time
from typing import Any

MATURE_S = 72 * 3600
NEIGHBOURS = 20
VIDEO_FORMATS = ("video", "reel")


def _log(v: int | None) -> float:
    return math.log10(max(int(v or 0), 1))


def _z(x: float, sample: list[float]) -> float | None:
    if len(sample) < 8:
        return None
    sd = statistics.stdev(sample)
    return (x - statistics.mean(sample)) / sd if sd > 0.03 else None


def _intent_rate(p: dict[str, Any]) -> float | None:
    views = p.get("views") or 0
    if views <= 0:
        return None
    saves = p.get("saves")
    shares = p.get("shares")
    if saves is None and shares is None:
        return None
    return ((saves or 0) + (shares or 0)) / views


def _is_pinned(p: dict[str, Any]) -> bool:
    raw = p.get("raw_json")
    if not raw:
        return False
    try:
        d = json.loads(raw) if isinstance(raw, str) else raw
        return bool(d.get("pinned"))
    except Exception:
        return False


def creator_baseline_stats(con: sqlite3.Connection, platform: str, handle: str, now: float | None = None) -> dict[str, Any]:
    """Compute baseline metrics strictly on video/reel posts (excluding slideshows)."""
    now = now or time.time()
    rows = [
        dict(r)
        for r in con.execute(
            """
            SELECT * FROM posts
            WHERE platform=? AND handle=?
            ORDER BY COALESCE(created_ts, 0) DESC
            """,
            (platform, handle.lower().lstrip("@")),
        ).fetchall()
    ]
    videos = [r for r in rows if (r.get("format") or "video") in VIDEO_FORMATS and (r.get("views") or 0) > 0]
    slideshows = [r for r in rows if r.get("format") == "slideshow"]

    if not videos:
        return {
            "total_posts": len(rows),
            "video_count": 0,
            "slideshow_count": len(slideshows),
            "video_share": 0.0,
            "median_views": 0,
            "p90_views": 0,
            "best_views": 0,
            "best_x_median": 0.0,
            "median_intent_rate": None,
            "posts_per_week": 0.0,
            "latest_post_age_days": None,
        }

    mature = [v for v in videos if v.get("created_ts") and (now - v["created_ts"]) >= MATURE_S]
    pool = mature if len(mature) >= 6 else videos
    views_sorted = sorted(v["views"] for v in pool)
    med = float(statistics.median(views_sorted))
    p90 = views_sorted[min(len(views_sorted) - 1, int(0.9 * len(views_sorted)))]
    best = max(videos, key=lambda v: v["views"] or 0)

    intents = [ir for v in pool if (ir := _intent_rate(v)) is not None]
    timestamps = sorted([r["created_ts"] for r in rows if r.get("created_ts") and not _is_pinned(r)])
    if len(timestamps) >= 2:
        span_weeks = max((timestamps[-1] - timestamps[0]) / (7 * 86400), 1.0)
        ppw = round(len(timestamps) / span_weeks, 2)
    else:
        ppw = 0.0

    latest_ts = max((r["created_ts"] for r in rows if r.get("created_ts")), default=None)
    age_days = round((now - latest_ts) / 86400.0, 1) if latest_ts else None

    return {
        "total_posts": len(rows),
        "video_count": len(videos),
        "slideshow_count": len(slideshows),
        "video_share": round(len(videos) / max(len(rows), 1), 3),
        "median_views": int(round(med)),
        "p90_views": int(p90),
        "best_views": int(best["views"] or 0),
        "best_post_id": best["post_id"],
        "best_x_median": round((best["views"] or 0) / max(med, 1.0), 2),
        "median_intent_rate": round(float(statistics.median(intents)), 4) if intents else None,
        "posts_per_week": ppw,
        "latest_post_age_days": age_days,
    }


def find_outliers_and_controls(
    con: sqlite3.Connection,
    platform: str = "tiktok",
    *,
    k: float = 2.0,
    floor: int = 20_000,
    min_videos: int = 12,
    max_age_days: int = 730,
    now: float | None = None,
    seed: int = 11,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Compute leave-one-out log10(views) z-scores & 1:1 same-creator median controls."""
    now = now or time.time()
    rng = random.Random(seed)
    outliers: list[dict[str, Any]] = []
    controls: list[dict[str, Any]] = []

    creators = con.execute(
        "SELECT * FROM creators WHERE platform=? AND status='active'",
        (platform,),
    ).fetchall()

    for cr in creators:
        rows = [
            dict(r)
            for r in con.execute(
                """
                SELECT * FROM posts
                WHERE platform=? AND handle=? AND format IN ('video', 'reel')
                  AND views IS NOT NULL AND views > 0 AND created_ts IS NOT NULL
                ORDER BY created_ts DESC
                """,
                (platform, cr["handle"]),
            ).fetchall()
        ]
        if len(rows) < min_videos:
            continue

        logs = [_log(r["views"]) for r in rows]
        med_views = statistics.median(r["views"] for r in rows)
        half = NEIGHBOURS // 2

        scored: list[dict[str, Any]] = []
        for idx, r in enumerate(rows):
            other = logs[:idx] + logs[idx + 1 :]
            z_all = _z(logs[idx], other)
            lo = max(0, idx - half)
            hi = min(len(rows), idx + half + 1)
            local_sample = logs[lo:idx] + logs[idx + 1 : hi]
            z_loc = _z(logs[idx], local_sample) if len(local_sample) >= 8 else z_all
            like_rate = (r["likes"] / r["views"]) if (r.get("likes") is not None and r["views"]) else None

            scored.append(
                {
                    **r,
                    "z": z_all,
                    "local_z": z_loc,
                    "x_median": r["views"] / max(med_views, 1.0),
                    "like_rate": like_rate,
                    "intent_rate": _intent_rate(r),
                }
            )

        used_controls: set[str] = set()
        for cand in scored:
            age_s = now - cand["created_ts"]
            if age_s < MATURE_S or age_s > max_age_days * 86400:
                continue
            if cand["views"] < floor:
                continue
            if cand["z"] is None or cand["z"] < k:
                continue
            if cand["local_z"] is not None and cand["local_z"] < 1.25:
                continue
            if not cand["likes_hidden"] and cand["like_rate"] is not None and cand["like_rate"] < 0.006:
                continue

            pool = [
                c
                for c in scored
                if c["post_id"] != cand["post_id"]
                and c["post_id"] not in used_controls
                and (now - c["created_ts"]) >= MATURE_S
                and abs(c["created_ts"] - cand["created_ts"]) <= 60 * 86400
                and c["z"] is not None
                and abs(c["z"]) <= 0.45
            ]
            if not pool:
                pool = [
                    c
                    for c in scored
                    if c["post_id"] != cand["post_id"]
                    and c["post_id"] not in used_controls
                    and (now - c["created_ts"]) >= MATURE_S
                    and c["z"] is not None
                    and abs(c["z"]) <= 0.55
                ]
            if not pool:
                continue

            pool.sort(key=lambda c: abs(c["z"]))
            ctrl = rng.choice(pool[: min(3, len(pool))])
            used_controls.add(ctrl["post_id"])
            outliers.append(cand)
            controls.append(ctrl)

    return outliers, controls


def persist_outlier_pairs(
    con: sqlite3.Connection,
    platform: str = "tiktok",
    *,
    k: float = 2.0,
    floor: int = 15_000,
    min_videos: int = 12,
    max_age_days: int = 730,
) -> dict[str, Any]:
    """Detect 1:1 paired outliers vs median controls and persist into outlier_pairs."""
    now = time.time()
    threshold_used = f"z>={k}"
    outs, ctrls = find_outliers_and_controls(
        con, platform, k=k, floor=floor, min_videos=min_videos, max_age_days=max_age_days, now=now
    )
    if len(outs) < 20:
        outs2, ctrls2 = find_outliers_and_controls(
            con, platform, k=1.85, floor=floor, min_videos=min_videos, max_age_days=max_age_days, now=now
        )
        filtered_o, filtered_c = [], []
        for o, c in zip(outs2, ctrls2):
            if o["z"] >= k or (o["z"] >= 1.85 and o["x_median"] >= 4.0):
                filtered_o.append(o)
                filtered_c.append(c)
        if len(filtered_o) > len(outs):
            outs, ctrls = filtered_o, filtered_c
            threshold_used = "z>=1.85 & x_median>=4.0 (fallback)"

    con.execute("DELETE FROM outlier_pairs WHERE platform=?", (platform,))
    for o, c in zip(outs, ctrls):
        pair_id = f"{platform}:{o['handle']}:{o['post_id']}"
        con.execute(
            """
            INSERT OR REPLACE INTO outlier_pairs (
                pair_id, platform, handle, outlier_post_id, control_post_id,
                z_score, local_z, x_median, intent_rate, created_ts
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                pair_id,
                platform,
                o["handle"],
                o["post_id"],
                c["post_id"],
                round(float(o["z"]), 3),
                round(float(o["local_z"]), 3) if o.get("local_z") is not None else None,
                round(float(o["x_median"]), 2),
                round(float(o["intent_rate"]), 5) if o.get("intent_rate") is not None else None,
                float(o["created_ts"]),
            ),
        )
    con.commit()
    return {
        "platform": platform,
        "pairs_persisted": len(outs),
        "unique_creators": len({o["handle"] for o in outs}),
        "threshold_used": threshold_used,
    }
