"""Concurrent TikTok collector using the vendored signed-out yt-dlp reader."""
from __future__ import annotations

import random
import sqlite3
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any

from kit import store
from kit.collectors import tiktok_reader as tt_reader


def _normalize_post(handle: str, item: dict[str, Any], fetched_ts: float) -> dict[str, Any]:
    post_id = str(item["post_id"])
    is_photo = bool(item.get("is_photo"))
    clean_h = handle.lower().lstrip("@")
    return {
        "platform": "tiktok",
        "post_id": post_id,
        "handle": clean_h,
        "url": f"https://www.tiktok.com/@{clean_h}/video/{post_id}",
        "created_ts": float(item["created_ts"]) if item.get("created_ts") else None,
        "format": "slideshow" if is_photo else "video",
        "duration_s": None,
        "caption": item.get("caption") or "",
        "views": item.get("views"),
        "likes": item.get("likes"),
        "comments": item.get("comments"),
        "shares": item.get("shares"),
        "saves": item.get("saves"),
        "likes_hidden": 0,
        "thumb_url": item.get("cover"),
        "video_url": None,
        "raw_json": {
            "pinned": bool(item.get("pinned")),
            "slides": item.get("slides", 0),
            "music_title": item.get("music_title"),
            "music_original": bool(item.get("music_original")),
            "text_language": item.get("text_language"),
        },
        "fetched_ts": fetched_ts,
    }


def fetch_one_account(handle: str, n: int = 35, timeout: int = 60) -> dict[str, Any]:
    clean = handle.lower().lstrip("@").strip()
    time.sleep(random.uniform(0.25, 0.75))
    try:
        prof, items, err = tt_reader.fetch(clean, n=n, timeout=timeout)
    except tt_reader.Refused as exc:
        return {"handle": clean, "status": "refused", "error": str(exc)[:120], "profile": None, "posts": []}
    except Exception as exc:
        return {"handle": clean, "status": "error", "error": str(exc)[:120], "profile": None, "posts": []}

    if prof is None:
        return {"handle": clean, "status": "missing", "error": err[:120], "profile": None, "posts": []}
    if prof.get("private"):
        return {"handle": clean, "status": "private", "error": "", "profile": prof, "posts": []}

    now = time.time()
    posts = [_normalize_post(clean, it, now) for it in items]
    return {"handle": clean, "status": "active" if posts else "no_posts", "error": "", "profile": prof, "posts": posts}


def ingest_handles(
    con: sqlite3.Connection,
    handles_with_tags: list[tuple[str, str]],
    *,
    n: int = 35,
    workers: int = 3,
    timeout: int = 60,
) -> dict[str, Any]:
    seen: dict[str, str] = {}
    for h, tag in handles_with_tags:
        ch = h.lower().lstrip("@").strip()
        if ch and ch not in seen:
            seen[ch] = tag

    results: list[dict[str, Any]] = []
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futs = {pool.submit(fetch_one_account, h, n, timeout): h for h in seen}
        for fut in as_completed(futs):
            results.append(fut.result())

    counts: dict[str, int] = {}
    total_posts = 0
    now = time.time()

    for res in results:
        h = res["handle"]
        st = res["status"]
        counts[st] = counts.get(st, 0) + 1
        prof = res.get("profile") or {}
        store.upsert_creator(
            con,
            {
                "platform": "tiktok",
                "handle": h,
                "account_id": prof.get("account_id"),
                "display_name": prof.get("nickname"),
                "followers": prof.get("followers"),
                "bio": prof.get("bio"),
                "category_tag": seen.get(h),
                "status": st,
                "last_fetched_ts": now,
                "notes": res.get("error") or None,
            },
        )
        if res["posts"]:
            total_posts += store.upsert_posts(con, res["posts"])

    con.commit()
    return {
        "attempted": len(seen),
        "status_counts": counts,
        "posts_upserted": total_posts,
    }
