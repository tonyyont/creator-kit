"""SQLite storage layer for Creator Kit."""
from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path
from typing import Any

from kit import config

SCHEMA_SQL = """
PRAGMA journal_mode=WAL;
PRAGMA foreign_keys=ON;

CREATE TABLE IF NOT EXISTS creators (
    platform TEXT NOT NULL,
    handle TEXT NOT NULL,
    account_id TEXT,
    display_name TEXT,
    followers INTEGER,
    bio TEXT,
    category_tag TEXT,
    is_style_donor INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'candidate',
    last_fetched_ts REAL,
    notes TEXT,
    PRIMARY KEY (platform, handle)
);

CREATE TABLE IF NOT EXISTS posts (
    platform TEXT NOT NULL,
    post_id TEXT NOT NULL,
    handle TEXT NOT NULL,
    url TEXT NOT NULL,
    created_ts REAL,
    format TEXT,
    duration_s REAL,
    caption TEXT,
    views INTEGER,
    likes INTEGER,
    comments INTEGER,
    shares INTEGER,
    saves INTEGER,
    likes_hidden INTEGER NOT NULL DEFAULT 0,
    thumb_url TEXT,
    video_url TEXT,
    raw_json TEXT,
    fetched_ts REAL NOT NULL,
    PRIMARY KEY (platform, post_id)
);

CREATE INDEX IF NOT EXISTS idx_posts_creator_time
    ON posts(platform, handle, created_ts DESC);

CREATE TABLE IF NOT EXISTS outlier_pairs (
    pair_id TEXT PRIMARY KEY,
    platform TEXT NOT NULL,
    handle TEXT NOT NULL,
    outlier_post_id TEXT NOT NULL,
    control_post_id TEXT NOT NULL,
    z_score REAL,
    local_z REAL,
    x_median REAL,
    intent_rate REAL,
    created_ts REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS blind_labels (
    blind_id TEXT PRIMARY KEY,
    post_id TEXT NOT NULL,
    platform TEXT NOT NULL,
    labels_json TEXT NOT NULL,
    labeled_ts REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS formats (
    format_slug TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'candidate',
    lift_x REAL,
    p_value REAL,
    spec_yaml TEXT,
    updated_ts REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS daily_prompts (
    prompt_date TEXT NOT NULL,
    rank INTEGER NOT NULL,
    format_slug TEXT,
    artifact_ref TEXT,
    hook_text TEXT,
    outline_json TEXT,
    picked INTEGER NOT NULL DEFAULT 0,
    recorded_ts REAL,
    PRIMARY KEY (prompt_date, rank)
);

CREATE TABLE IF NOT EXISTS experiments (
    exp_id TEXT PRIMARY KEY,
    post_date TEXT NOT NULL,
    platform TEXT NOT NULL,
    format_slug TEXT,
    post_url TEXT,
    views_72h INTEGER,
    hold_3s_pct REAL,
    avg_watch_pct REAL,
    saves_72h INTEGER,
    shares_72h INTEGER,
    builder_comments INTEGER,
    notes TEXT
);
"""


def connect(db_path: Path | None = None) -> sqlite3.Connection:
    config.ensure_dirs()
    path = db_path or config.DB_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(path), timeout=30)
    con.row_factory = sqlite3.Row
    con.executescript(SCHEMA_SQL)
    return con


def upsert_creator(con: sqlite3.Connection, row: dict[str, Any]) -> None:
    now = time.time()
    data = {
        "platform": row["platform"],
        "handle": row["handle"].lower().lstrip("@"),
        "account_id": row.get("account_id"),
        "display_name": row.get("display_name"),
        "followers": row.get("followers"),
        "bio": row.get("bio"),
        "category_tag": row.get("category_tag"),
        "is_style_donor": int(bool(row.get("is_style_donor", 0))),
        "status": row.get("status", "candidate"),
        "last_fetched_ts": row.get("last_fetched_ts", now),
        "notes": row.get("notes"),
    }
    con.execute(
        """
        INSERT INTO creators (
            platform, handle, account_id, display_name, followers, bio,
            category_tag, is_style_donor, status, last_fetched_ts, notes
        ) VALUES (
            :platform, :handle, :account_id, :display_name, :followers, :bio,
            :category_tag, :is_style_donor, :status, :last_fetched_ts, :notes
        )
        ON CONFLICT(platform, handle) DO UPDATE SET
            account_id = COALESCE(excluded.account_id, creators.account_id),
            display_name = COALESCE(excluded.display_name, creators.display_name),
            followers = COALESCE(excluded.followers, creators.followers),
            bio = COALESCE(excluded.bio, creators.bio),
            category_tag = COALESCE(excluded.category_tag, creators.category_tag),
            is_style_donor = CASE WHEN excluded.is_style_donor = 1 THEN 1 ELSE creators.is_style_donor END,
            status = excluded.status,
            last_fetched_ts = excluded.last_fetched_ts,
            notes = COALESCE(excluded.notes, creators.notes)
        """,
        data,
    )


def upsert_posts(con: sqlite3.Connection, posts: list[dict[str, Any]]) -> int:
    now = time.time()
    count = 0
    for p in posts:
        raw = p.get("raw_json")
        if raw is not None and not isinstance(raw, str):
            raw = json.dumps(raw)
        row = {
            "platform": p["platform"],
            "post_id": str(p["post_id"]),
            "handle": p["handle"].lower().lstrip("@"),
            "url": p["url"],
            "created_ts": p.get("created_ts"),
            "format": p.get("format", "reel"),
            "duration_s": p.get("duration_s"),
            "caption": p.get("caption") or "",
            "views": p.get("views"),
            "likes": p.get("likes"),
            "comments": p.get("comments"),
            "shares": p.get("shares"),
            "saves": p.get("saves"),
            "likes_hidden": int(bool(p.get("likes_hidden", 0))),
            "thumb_url": p.get("thumb_url"),
            "video_url": p.get("video_url"),
            "raw_json": raw,
            "fetched_ts": p.get("fetched_ts", now),
        }
        con.execute(
            """
            INSERT INTO posts (
                platform, post_id, handle, url, created_ts, format, duration_s,
                caption, views, likes, comments, shares, saves, likes_hidden,
                thumb_url, video_url, raw_json, fetched_ts
            ) VALUES (
                :platform, :post_id, :handle, :url, :created_ts, :format, :duration_s,
                :caption, :views, :likes, :comments, :shares, :saves, :likes_hidden,
                :thumb_url, :video_url, :raw_json, :fetched_ts
            )
            ON CONFLICT(platform, post_id) DO UPDATE SET
                url = excluded.url,
                created_ts = COALESCE(excluded.created_ts, posts.created_ts),
                format = COALESCE(excluded.format, posts.format),
                duration_s = COALESCE(excluded.duration_s, posts.duration_s),
                caption = CASE WHEN length(excluded.caption) > 0 THEN excluded.caption ELSE posts.caption END,
                views = COALESCE(excluded.views, posts.views),
                likes = COALESCE(excluded.likes, posts.likes),
                comments = COALESCE(excluded.comments, posts.comments),
                shares = COALESCE(excluded.shares, posts.shares),
                saves = COALESCE(excluded.saves, posts.saves),
                likes_hidden = excluded.likes_hidden,
                thumb_url = COALESCE(excluded.thumb_url, posts.thumb_url),
                video_url = COALESCE(excluded.video_url, posts.video_url),
                raw_json = COALESCE(excluded.raw_json, posts.raw_json),
                fetched_ts = excluded.fetched_ts
            """,
            row,
        )
        count += 1
    return count


def summary_stats(con: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = con.execute(
        """
        SELECT platform, COUNT(*) AS posts, COUNT(DISTINCT handle) AS creators,
               SUM(CASE WHEN views IS NOT NULL AND views > 0 THEN 1 ELSE 0 END) AS posts_with_views
        FROM posts
        GROUP BY platform
        """
    ).fetchall()
    return [dict(r) for r in rows]
