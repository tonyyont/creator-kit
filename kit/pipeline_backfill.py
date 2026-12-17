"""Deep backfill over active peer creators and 1:1 paired outlier extraction."""
from __future__ import annotations

from typing import Any

from kit import config, outliers, store
from kit.collectors import tiktok as tt_collector


def run_backfill(con=None, *, n: int = 100, workers: int = 3, timeout: int = 90) -> dict[str, Any]:
    con = con or store.connect()
    default_arch = next(iter(config.ARCHETYPES.keys()), "storytime_commentary")
    rows = con.execute(
        "SELECT handle, category_tag FROM creators WHERE platform='tiktok' AND status IN ('active', 'candidate') ORDER BY COALESCE(followers, 0) DESC"
    ).fetchall()
    targets = [(r["handle"], r["category_tag"] or default_arch) for r in rows]
    print(f"[backfill] Fetching up to {n} posts across {len(targets)} creators (workers={workers})...", flush=True)

    before_posts = con.execute("SELECT COUNT(*) FROM posts WHERE platform='tiktok'").fetchone()[0]
    res = tt_collector.ingest_handles(con, targets, n=n, workers=workers, timeout=timeout)
    con.execute(
        """
        UPDATE creators SET status='active'
        WHERE platform='tiktok' AND status IN ('refused', 'error', 'no_posts', 'candidate')
          AND handle IN (
            SELECT handle FROM posts WHERE platform='tiktok' AND format='video'
            GROUP BY handle HAVING COUNT(*) >= 8
          )
        """
    )
    con.commit()

    after_posts = con.execute("SELECT COUNT(*) FROM posts WHERE platform='tiktok' AND format='video'").fetchone()[0]
    pair_res = outliers.persist_outlier_pairs(con, "tiktok", k=2.0, floor=15_000, min_videos=12)
    print(f"[backfill] Video posts: {before_posts} -> {after_posts} | Pairs: {pair_res}", flush=True)
    return {
        "ingest": res,
        "video_posts_total": after_posts,
        **pair_res,
    }
