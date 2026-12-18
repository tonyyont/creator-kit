"""Optional two-way sync with a Hookset briefing app (ingest, taste profile, tracked creators)."""
from __future__ import annotations

import base64
import datetime as dt
import io
import json
import os
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

import yaml
from PIL import Image

from kit import cards, config

BATCH_SIZE = 5
DEFAULT_TIMEOUT = 15
READ_TIMEOUT = 5


def _parse_env_file(path: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    if not path.exists():
        return out
    try:
        for raw_line in path.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#"):
                continue
            if line.startswith("export "):
                line = line[7:].strip()
            if "=" not in line:
                continue
            k, v = line.split("=", 1)
            key = k.strip()
            val = v.strip().strip('"').strip("'")
            if key:
                out[key] = val
    except Exception:
        pass
    return out


def _resolve_config() -> dict[str, str]:
    env_file = _parse_env_file(config.ROOT / ".hookset.env")
    hs_cfg = config.HOOKSET_CFG or {}
    token_env_name = str(hs_cfg.get("token_env") or "HOOKSET_INGEST_TOKEN").strip() or "HOOKSET_INGEST_TOKEN"

    url = (
        os.environ.get("HOOKSET_URL", "").strip()
        or env_file.get("HOOKSET_URL", "").strip()
        or str(hs_cfg.get("url") or "").strip()
    ).rstrip("/")

    token = (
        os.environ.get(token_env_name, "").strip()
        or os.environ.get("HOOKSET_INGEST_TOKEN", "").strip()
        or env_file.get(token_env_name, "").strip()
        or env_file.get("HOOKSET_INGEST_TOKEN", "").strip()
        or str(hs_cfg.get("token") or "").strip()
    )

    raw_cohort = (
        os.environ.get("HOOKSET_COHORT", "").strip()
        or env_file.get("HOOKSET_COHORT", "").strip()
        or str(hs_cfg.get("cohort") or "builder").strip()
    ).lower()
    cohort = "broad" if raw_cohort == "broad" else "builder"

    return {"url": url, "token": token, "cohort": cohort, "token_env": token_env_name}


def is_configured() -> bool:
    cfg = _resolve_config()
    return bool(cfg["url"] and cfg["token"])


def get_cohort(override: str | None = None) -> str:
    if override:
        return "broad" if override.strip().lower() == "broad" else "builder"
    return _resolve_config()["cohort"]


def _http_json(
    method: str,
    url: str,
    *,
    token: str,
    payload: dict[str, Any] | None = None,
    timeout: int = DEFAULT_TIMEOUT,
) -> dict[str, Any]:
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/json",
    }
    data: bytes | None = None
    if payload is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(payload).encode("utf-8")

    req = urllib.request.Request(url, data=data, headers=headers, method=method.upper())
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read().decode("utf-8")
        return json.loads(raw) if raw.strip() else {}


def _encode_keyframe_312(jpg_path: Path) -> str:
    with Image.open(jpg_path) as im:
        rgb = im.convert("RGB")
        rgb.thumbnail((312, 360), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        rgb.save(buf, format="JPEG", quality=82, optimize=True)
    return base64.b64encode(buf.getvalue()).decode("ascii")


def _collect_keyframes(kf_dir: Path, prefix: str, card_key: str) -> list[dict[str, str]]:
    if not kf_dir.exists():
        return []
    labels = ("0.0s", "2.5s", "5.0s")
    frames: list[dict[str, str]] = []
    for i, lbl in enumerate(labels):
        jpg = kf_dir / f"{prefix}_v2_{i}.jpg"
        if not jpg.exists() or jpg.stat().st_size < 1000:
            continue
        try:
            frames.append({
                "label": lbl,
                "key": f"{card_key}_{i}",
                "b64": _encode_keyframe_312(jpg),
            })
        except Exception:
            continue
    return frames


def _load_format_map() -> dict[str, dict[str, Any]]:
    lib_yaml = config.DATA_DIR / "library" / "formats_library.yaml"
    if not lib_yaml.exists():
        return {}
    try:
        lib_data = yaml.safe_load(lib_yaml.read_text(encoding="utf-8")) or {}
        return {str(f["slug"]): f for f in (lib_data.get("formats") or []) if f.get("slug")}
    except Exception:
        return {}


def _next_beat_safe(spoken_hook: str, transcript_head: str) -> str:
    fn = getattr(cards, "_extract_next_beat", None)
    if callable(fn):
        try:
            return str(fn(spoken_hook, transcript_head) or "")
        except Exception:
            pass
    head_words = (transcript_head or "").split()
    hook_words = (spoken_hook or "").split()
    if len(head_words) <= len(hook_words) + 4:
        return ""
    rem = " ".join(head_words[len(hook_words):]).lstrip(" ,.;:-—")
    return (rem[0].upper() + rem[1:]) if len(rem) >= 18 else ""


def _build_breakout_cards(today: str, cohort: str) -> list[dict[str, Any]]:
    wk_json = config.DATA_DIR / "weekly" / today / "weekly_breakouts.json"
    if not wk_json.exists():
        return []
    data = json.loads(wk_json.read_text(encoding="utf-8")) or {}
    items = data.get("items") or []
    kf_dir = config.DATA_DIR / "cards" / today / "_keyframes"

    out: list[dict[str, Any]] = []
    for it in items:
        rank = int(it.get("rank") or (len(out) + 1))
        url = str(it.get("url") or "")
        post_id = str(it.get("post_id") or cards._extract_post_id(url) or "")
        handle = str(it.get("handle") or "").lstrip("@").strip().lower()
        spoken_hook = str(it.get("spoken_hook") or "").strip()
        transcript_head = str(it.get("transcript_head") or "").strip()
        next_beat = _next_beat_safe(spoken_hook, transcript_head)
        safe_card_key = f"bk_{cohort}_{post_id or rank}"
        frames = _collect_keyframes(kf_dir, f"wk_{rank:02d}_{post_id}", safe_card_key)

        card: dict[str, Any] = {
            "deck_type": "breakout",
            "deck_date": today,
            "rank": rank,
            "post_id": post_id or None,
            "handle": handle or None,
            "hook_category": it.get("hook_category") or None,
            "style": it.get("recommended_style") or it.get("style") or None,
            "headline": str(it.get("template") or spoken_hook or f"Breakout #{rank}").strip(),
            "subhead": spoken_hook or None,
            "next_beat": next_beat or None,
            "tony_remix": it.get("creator_remix") or it.get("tony_remix") or None,
            "source_url": url or None,
            "metrics": {
                "views": it.get("views"),
                "median_views": it.get("median_views"),
                "x_median": it.get("x_median"),
                "z_score": it.get("z_score"),
                "intent_pct": it.get("intent_pct"),
                "duration_s": it.get("duration_s"),
                "word_count": it.get("word_count"),
                "wpm": it.get("wpm"),
            },
        }
        if frames:
            card["frames_b64"] = frames
        out.append(card)
    return out


def _build_daily_cards(con, today: str, cohort: str) -> list[dict[str, Any]]:
    rows = con.execute(
        "SELECT rank, format_slug, artifact_ref, hook_text, outline_json FROM daily_prompts WHERE prompt_date=? ORDER BY rank",
        (today,),
    ).fetchall()
    if not rows:
        return []
    fmt_map = _load_format_map()
    kf_dir = config.DATA_DIR / "cards" / today / "_keyframes"

    out: list[dict[str, Any]] = []
    for r in rows:
        try:
            c = json.loads(r["outline_json"]) if r["outline_json"] else {}
        except Exception:
            c = {}
        rank = int(c.get("rank") or r["rank"])
        fslug = str(c.get("format_slug") or r["format_slug"] or "")
        fspec = fmt_map.get(fslug, {})
        exs = fspec.get("exemplars") or []
        ex = exs[0] if exs else {}
        ex_url = str(ex.get("url") or "")
        ex_handle = str(ex.get("handle") or "").lstrip("@").strip().lower()
        ex_pid = cards._extract_post_id(ex_url)
        safe_card_key = f"daily_{cohort}_{today}_{rank}"
        frames = _collect_keyframes(kf_dir, f"daily_{rank:02d}_{ex_pid or 'none'}", safe_card_key)

        headline = str(c.get("spoken_opener") or c.get("on_screen_hook") or r["hook_text"] or f"Prompt #{rank}").strip()
        subhead = str(c.get("on_screen_hook") or "").strip() or None
        beats = [str(b) for b in (c.get("beats") or []) if str(b).strip()]

        card: dict[str, Any] = {
            "deck_type": "daily",
            "deck_date": today,
            "rank": rank,
            "post_id": ex_pid or None,
            "handle": ex_handle or None,
            "hook_category": fslug or None,
            "style": c.get("style") or None,
            "headline": headline,
            "subhead": subhead,
            "artifact_ref": c.get("artifact_ref") or r["artifact_ref"] or None,
            "beats": beats,
            "proof_to_grab": c.get("proof_to_grab") or None,
            "shooting_note": c.get("shooting_note") or None,
            "source_url": ex_url or None,
            "metrics": {},
        }
        if frames:
            card["frames_b64"] = frames
        out.append(card)
    return out


def push_deck(con, *, date_str: str = "", deck: str = "all", cohort: str | None = None) -> dict[str, Any]:
    """Push rendered daily/breakout cards to Hookset in chunks of 5."""
    cfg = _resolve_config()
    today = date_str or dt.date.today().isoformat()
    eff_cohort = get_cohort(cohort)
    if not cfg["url"] or not cfg["token"]:
        return {
            "ok": False,
            "skipped": True,
            "reason": f"Hookset not configured (set HOOKSET_URL and {cfg['token_env']} in env or .hookset.env)",
            "date": today,
            "deck": deck,
        }

    payload_cards: list[dict[str, Any]] = []
    if deck in ("breakouts", "all"):
        payload_cards.extend(_build_breakout_cards(today, eff_cohort))
    if deck in ("daily", "all"):
        payload_cards.extend(_build_daily_cards(con, today, eff_cohort))

    if not payload_cards:
        return {
            "ok": True,
            "skipped": True,
            "reason": "no cards found to sync",
            "cohort": eff_cohort,
            "date": today,
            "deck": deck,
            "pushed": 0,
        }

    endpoint = f"{cfg['url']}/api/ingest"
    inserted = 0
    updated = 0
    auto_muted = 0
    skipped_decided = 0
    batches = 0
    errors: list[str] = []

    for i in range(0, len(payload_cards), BATCH_SIZE):
        chunk = payload_cards[i : i + BATCH_SIZE]
        batches += 1
        try:
            res = _http_json(
                "POST",
                endpoint,
                token=cfg["token"],
                payload={
                    "cohort": eff_cohort,
                    "deck_date": today,
                    "cards": chunk,
                },
                timeout=DEFAULT_TIMEOUT,
            )
            inserted += int(res.get("inserted") or 0)
            updated += int(res.get("updated") or 0)
            auto_muted += int(res.get("auto_muted") or 0)
            skipped_decided += int(res.get("skipped_decided") or 0)
        except urllib.error.HTTPError as exc:
            body_preview = ""
            try:
                body_preview = exc.read().decode("utf-8", errors="replace")[:160]
            except Exception:
                pass
            errors.append(f"batch {batches}: HTTP {exc.code} {body_preview}")
        except Exception as exc:
            errors.append(f"batch {batches}: {str(exc)[:160]}")

    return {
        "ok": len(errors) == 0,
        "cohort": eff_cohort,
        "date": today,
        "deck": deck,
        "pushed": len(payload_cards),
        "batches": batches,
        "inserted": inserted,
        "updated": updated,
        "auto_muted": auto_muted,
        "skipped_decided": skipped_decided,
        "errors": errors,
    }


def fetch_taste_profile(cohort: str | None = None) -> dict[str, Any] | None:
    """Fetch taste profile from Hookset (5s timeout). Returns None when unconfigured or offline."""
    cfg = _resolve_config()
    if not cfg["url"] or not cfg["token"]:
        return None
    eff_cohort = cohort if cohort else cfg["cohort"]
    qs = urllib.parse.urlencode({"cohort": eff_cohort})
    url = f"{cfg['url']}/api/taste-profile?{qs}"
    try:
        res = _http_json("GET", url, token=cfg["token"], timeout=READ_TIMEOUT)
        return res if isinstance(res, dict) else None
    except Exception:
        return None


def fetch_tracked_creators(
    cohort: str | None = None,
    status: str = "pending",
    platform: str | None = None,
) -> list[dict[str, Any]]:
    """Fetch tracked creators from Hookset. Returns [] when unconfigured or offline."""
    cfg = _resolve_config()
    if not cfg["url"] or not cfg["token"]:
        return []
    params: dict[str, str] = {"status": status}
    if cohort:
        params["cohort"] = cohort
    if platform:
        params["platform"] = platform
    url = f"{cfg['url']}/api/tracked-creators?{urllib.parse.urlencode(params)}"
    try:
        res = _http_json("GET", url, token=cfg["token"], timeout=READ_TIMEOUT)
        rows = res.get("tracked_creators") if isinstance(res, dict) else None
        return [dict(r) for r in rows] if isinstance(rows, list) else []
    except Exception:
        return []


def mark_tracked_creators(cohort: str, results: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Report tracked-creator enrichment results back to Hookset via PATCH /api/tracked-creators."""
    cfg = _resolve_config()
    if not cfg["url"] or not cfg["token"] or not results:
        return None
    url = f"{cfg['url']}/api/tracked-creators"
    try:
        res = _http_json(
            "PATCH",
            url,
            token=cfg["token"],
            payload={"cohort": get_cohort(cohort), "results": results},
            timeout=DEFAULT_TIMEOUT,
        )
        return res if isinstance(res, dict) else None
    except Exception:
        return None
