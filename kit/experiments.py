"""72-hour post-publish experiment tracker and format/style scorecard."""
from __future__ import annotations

import sqlite3
import statistics
import time
from typing import Any


def log_result(
    con: sqlite3.Connection,
    *,
    post_date: str,
    platform: str,
    format_slug: str,
    style: str,
    post_url: str = "",
    views_72h: int = 0,
    hold_3s_pct: float = 0.0,
    avg_watch_pct: float = 0.0,
    saves_72h: int = 0,
    shares_72h: int = 0,
    comments_72h: int = 0,
    notes: str = "",
) -> str:
    exp_id = f"{post_date}_{platform}_{format_slug}_{style}_{int(time.time())}"
    full_notes = f"style={style.upper()}" + (f" | {notes}" if notes else "")
    con.execute(
        """
        INSERT OR REPLACE INTO experiments (
            exp_id, post_date, platform, format_slug, post_url,
            views_72h, hold_3s_pct, avg_watch_pct, saves_72h, shares_72h, builder_comments, notes
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            exp_id,
            post_date,
            platform,
            format_slug,
            post_url,
            views_72h,
            hold_3s_pct,
            avg_watch_pct,
            saves_72h,
            shares_72h,
            comments_72h,
            full_notes,
        ),
    )
    con.commit()
    return exp_id


def build_scorecard(con: sqlite3.Connection) -> dict[str, Any]:
    rows = [dict(r) for r in con.execute("SELECT * FROM experiments ORDER BY post_date DESC").fetchall()]
    if not rows:
        return {"total_posts": 0, "rolling_median_views": 0, "by_format": [], "rows": []}

    views_all = [r["views_72h"] or 0 for r in rows if (r["views_72h"] or 0) > 0]
    med_views = float(statistics.median(views_all)) if views_all else 0.0

    by_fmt: dict[str, list[dict[str, Any]]] = {}
    for r in rows:
        by_fmt.setdefault(r["format_slug"] or "unknown", []).append(r)

    summary = []
    for fmt, items in by_fmt.items():
        vlist = [x["views_72h"] or 0 for x in items]
        hlist = [x["hold_3s_pct"] or 0.0 for x in items]
        wlist = [x["avg_watch_pct"] or 0.0 for x in items]
        ir_list = [
            ((x["saves_72h"] or 0) + (x["shares_72h"] or 0)) / max(x["views_72h"] or 1, 1)
            for x in items
            if (x["views_72h"] or 0) > 0
        ]
        fmed = float(statistics.median(vlist)) if vlist else 0.0
        mult = round(fmed / med_views, 2) if med_views > 0 else 0.0
        verdict = "WINNER (>=2x)" if (len(items) >= 2 and mult >= 2.0) else ("RETIRE (<0.5x)" if (len(items) >= 3 and mult < 0.5) else "TESTING")
        summary.append({
            "format_slug": fmt,
            "n": len(items),
            "median_views": int(round(fmed)),
            "vs_rolling_x": mult,
            "avg_3s_hold": round(statistics.mean(hlist), 1) if hlist else 0.0,
            "avg_watch_pct": round(statistics.mean(wlist), 1) if wlist else 0.0,
            "intent_rate_pct": round(statistics.mean(ir_list) * 100, 2) if ir_list else 0.0,
            "verdict": verdict,
        })
    summary.sort(key=lambda x: x["vs_rolling_x"], reverse=True)
    return {
        "total_posts": len(rows),
        "rolling_median_views": int(round(med_views)),
        "by_format": summary,
        "rows": rows,
    }
