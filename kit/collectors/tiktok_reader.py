"""Signed-out TikTok profile & post reader backed by `yt-dlp --write-pages`."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

BLOB = re.compile(r'id="__UNIVERSAL_DATA_FOR_REHYDRATION__"[^>]*>(.*?)</script>', re.S)
GONE = {10202, 10221, 10222, 10223}
TAG = re.compile(r"#([^\s#@.,!?;:()\[\]{}\"']+)")
MENTION = re.compile(r"@([A-Za-z0-9_][A-Za-z0-9._]{1,23})")


class Refused(RuntimeError):
    """TikTok answered with a throttled or non-profile response."""


def parse_profile(html: str) -> dict[str, Any] | None:
    m = BLOB.search(html)
    if not m:
        raise Refused("no data blob in the profile page")
    d = json.loads(m[1]).get("__DEFAULT_SCOPE__", {}).get("webapp.user-detail")
    if d is None:
        raise Refused("no user-detail in the profile page")
    code = d.get("statusCode")
    if code in GONE:
        return None
    if code:
        raise Refused(f"profile statusCode {code}")
    info = d.get("userInfo") or {}
    u = info.get("user") or {}
    if not u.get("id"):
        raise Refused("profile without a user id")
    s2, s = info.get("statsV2") or {}, info.get("stats") or {}
    num = lambda k: int(s2.get(k) or s.get(k) or 0)
    return dict(
        account_id=str(u["id"]),
        sec_uid=u.get("secUid"),
        handle=u["uniqueId"].lower(),
        nickname=u.get("nickname"),
        bio=u.get("signature") or "",
        bio_link=(u.get("bioLink") or {}).get("link"),
        verified=int(bool(u.get("verified"))),
        seller=int(bool(u.get("ttSeller"))),
        private=int(bool(u.get("privateAccount"))),
        language=u.get("language"),
        created_ts=u.get("createTime"),
        followers=num("followerCount"),
        likes=num("heartCount"),
        videos=num("videoCount"),
        following=num("followingCount"),
    )


def parse_item(it: dict[str, Any]) -> dict[str, Any]:
    s2, s = it.get("statsV2") or {}, it.get("stats") or {}
    num = lambda k: None if (s2.get(k) is None and s.get(k) is None) else int(s2.get(k) or s.get(k) or 0)
    desc = it.get("desc") or " ".join(c.get("desc", "") for c in it.get("contents") or [])
    extra = [x for c in (it.get("contents") or []) for x in (c.get("textExtra") or [])] + (it.get("textExtra") or [])
    tags = {x["hashtagName"].lower() for x in extra if x.get("hashtagName")} | {t.lower() for t in TAG.findall(desc)}
    ments = {x["userUniqueId"].lower() for x in extra if x.get("userUniqueId")} | {m.lower().rstrip(".") for m in MENTION.findall(desc)}
    mu, v, ph = it.get("music") or {}, it.get("video") or {}, it.get("imagePost")
    return dict(
        post_id=str(it["id"]),
        account_id=str((it.get("author") or {}).get("id") or ""),
        created_ts=int(it.get("createTime") or 0),
        caption=desc,
        views=num("playCount"),
        likes=num("diggCount"),
        comments=num("commentCount"),
        shares=num("shareCount"),
        saves=num("collectCount"),
        is_photo=int(bool(ph)),
        slides=len((ph or {}).get("images") or []),
        music_id=mu.get("id"),
        music_title=mu.get("title"),
        music_author=mu.get("authorName"),
        music_original=int(bool(mu.get("original"))),
        tags=sorted(tags),
        mentions=sorted(ments),
        cover=v.get("cover"),
        pinned=int(bool(it.get("isPinnedItem"))),
        text_language=it.get("textLanguage"),
    )


def fetch(handle: str, n: int = 30, timeout: int = 90) -> tuple[dict[str, Any] | None, list[dict[str, Any]], str]:
    """Fetch profile & newest n posts signed out via yt-dlp."""
    tmp = Path(tempfile.mkdtemp(prefix="ckit-tt-"))
    try:
        p = subprocess.run(
            [
                "yt-dlp",
                "--ignore-config",
                "--flat-playlist",
                "-j",
                "--write-pages",
                "--no-warnings",
                "--playlist-end",
                str(n),
                f"https://www.tiktok.com/@{handle}",
            ],
            cwd=tmp,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        prof, posts, html = None, {}, None
        for f in sorted(tmp.glob("*.dump")):
            body = f.read_text(encoding="utf8", errors="replace")
            if "item_list" in f.name:
                try:
                    for it in json.loads(body).get("itemList") or []:
                        r = parse_item(it)
                        posts[r["post_id"]] = r
                except json.JSONDecodeError:
                    pass
            else:
                html = body
        if html is None:
            raise Refused((p.stderr or "no page").strip()[-200:])
        prof = parse_profile(html)
        if prof:
            posts = {k: v for k, v in posts.items() if v["account_id"] in ("", prof["account_id"])}
        return prof, sorted(posts.values(), key=lambda r: -r["created_ts"]), (p.stderr or "").strip()[-200:]
    except subprocess.TimeoutExpired:
        raise Refused("timeout")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
