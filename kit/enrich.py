"""Drain Hookset pending creators, prune muted creators, and refresh outlier pairs."""
from __future__ import annotations

import sqlite3
from typing import Any

from kit import config, hookset_sync, outliers
from kit.collectors import tiktok as tt_collector


def run_enrich(
    con: sqlite3.Connection,
    *,
    tracked_only: bool = True,
    backfill_n: int = 60,
    workers: int = 3,
) -> dict[str, Any]:
    """Enrich pending TikTok creators from Hookset and prune muted handles."""
    if not hookset_sync.is_configured():
        return {
            "ok": True,
            "skipped": True,
            "reason": "hookset not configured",
            "pending_found": 0,
            "posts_upserted": 0,
            "muted_pruned": 0,
        }

    cohort = hookset_sync.get_cohort()
    default_arch = next(iter(config.ARCHETYPES.keys()), "storytime_commentary")

    pending = hookset_sync.fetch_tracked_creators(cohort=cohort, status="pending", platform="tiktok")
    targets_map: dict[str, str] = {}
    pending_handles: list[str] = []
    for row in pending:
        h = str(row.get("handle") or "").strip().lstrip("@").lower()
        if not h:
            continue
        pending_handles.append(h)
        targets_map[h] = str(row.get("category_tag") or default_arch).strip() or default_arch

    if not tracked_only:
        local_rows = con.execute(
            "SELECT handle, category_tag FROM creators WHERE platform='tiktok' AND status='candidate'"
        ).fetchall()
        for r in local_rows:
            h = str(r["handle"]).strip().lstrip("@").lower()
            if h and h not in targets_map:
                targets_map[h] = str(r["category_tag"] or default_arch)

    ingest_res: dict[str, Any] = {"attempted": 0, "posts_upserted": 0, "status_counts": {}}
    posts_upserted = 0
    if targets_map:
        ingest_res = tt_collector.ingest_handles(
            con,
            list(targets_map.items()),
            n=backfill_n,
            workers=workers,
            timeout=60,
        )
        posts_upserted = int(ingest_res.get("posts_upserted") or 0)

    mark_results: list[dict[str, str]] = []
    activated: list[str] = []
    failed: list[str] = []
    for h in dict.fromkeys(pending_handles):
        post_count = int(
            con.execute(
                "SELECT COUNT(*) FROM posts WHERE platform='tiktok' AND LOWER(handle)=?",
                (h,),
            ).fetchone()[0]
        )
        if post_count >= 1:
            con.execute(
                "UPDATE creators SET status='active' WHERE platform='tiktok' AND LOWER(handle)=?",
                (h,),
            )
            activated.append(h)
            mark_results.append({"handle": h, "status": "synced", "note": f"{post_count} posts"})
        else:
            failed.append(h)
            mark_results.append({"handle": h, "status": "failed", "note": "0 posts fetched"})

    if activated:
        con.commit()

    mark_ack = hookset_sync.mark_tracked_creators(cohort, mark_results) if mark_results else None

    muted_pruned = 0
    profile = hookset_sync.fetch_taste_profile(cohort)
    if profile:
        muted_handles = [
            str(m).strip().lstrip("@").lower()
            for m in (profile.get("muted_handles") or [])
            if str(m).strip()
        ]
        for mh in muted_handles:
            cur = con.execute(
                "UPDATE creators SET status='muted' WHERE platform='tiktok' AND LOWER(handle)=? AND status!='muted'",
                (mh,),
            )
            muted_pruned += cur.rowcount
        if muted_pruned:
            con.commit()

    outlier_stats: dict[str, Any] | None = None
    if posts_upserted > 0:
        outlier_stats = outliers.persist_outlier_pairs(
            con,
            "tiktok",
            k=2.0,
            floor=15_000,
            min_videos=12,
        )

    return {
        "ok": True,
        "cohort": cohort,
        "tracked_only": tracked_only,
        "pending_found": len(pending_handles),
        "attempted": int(ingest_res.get("attempted") or 0),
        "posts_upserted": posts_upserted,
        "activated": activated,
        "failed": failed,
        "marked_remote": bool(mark_ack and mark_ack.get("ok")),
        "muted_pruned": muted_pruned,
        "outliers": outlier_stats,
    }
