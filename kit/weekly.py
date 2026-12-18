"""Rolling viral breakout monitor + Whisper spoken-hook generalization."""
from __future__ import annotations

import datetime as dt
import html
import json
import re
import statistics
import time
from pathlib import Path
from typing import Any

from kit import config, hookset_sync, llm, outliers, teardown
from kit.collectors import tiktok as tt_collector

WEEKLY_DIR = config.DATA_DIR / "weekly"
TRANSCRIPT_CACHE_PATH = WEEKLY_DIR / "transcript_cache.json"

HOOK_CATEGORIES = [
    "Role-Play Playbook",
    "Contrarian Warning",
    "Shortcut / Hidden Trick",
    "Curiosity Story / Myth",
    "Hard Question / Hot Take",
    "Proof / Number Reveal",
    "Credibility Transfer",
    "Direct Reframe / Callout",
]


def _load_tx_cache() -> dict[str, dict[str, Any]]:
    if TRANSCRIPT_CACHE_PATH.exists():
        try:
            data = json.loads(TRANSCRIPT_CACHE_PATH.read_text())
            if isinstance(data, dict):
                return data
        except Exception:
            pass
    return {}


def _save_tx_cache(cache: dict[str, dict[str, Any]]) -> None:
    TRANSCRIPT_CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
    TRANSCRIPT_CACHE_PATH.write_text(json.dumps(cache, indent=2))


def _collect_candidates(
    con,
    active_rows: list[Any],
    base_days: int,
    target_pool: int,
    *,
    require_2sigma: bool = False,
) -> tuple[list[dict[str, Any]], int]:
    now = time.time()
    windows = [base_days]
    for w in (30, 60, 90, 180, 365):
        if w > base_days and w not in windows:
            windows.append(w)

    default_arch = next(iter(config.ARCHETYPES.keys()), "storytime_commentary")
    vids_by_handle: dict[str, tuple[float, list[dict[str, Any]]]] = {}
    for cr in active_rows:
        h = cr["handle"]
        vids = [
            dict(r)
            for r in con.execute(
                """
                SELECT * FROM posts
                WHERE platform='tiktok' AND handle=? AND format='video'
                  AND views IS NOT NULL AND views > 0 AND created_ts IS NOT NULL
                ORDER BY created_ts DESC
                """,
                (h,),
            ).fetchall()
        ]
        if len(vids) >= 8:
            med = float(statistics.median(v["views"] for v in vids))
            logs = [outliers._log(v["views"]) for v in vids]
            for idx, v in enumerate(vids):
                other = logs[:idx] + logs[idx + 1 :]
                z_val = outliers._z(logs[idx], other)
                v["_z_score"] = round(float(z_val), 2) if z_val is not None else None
                v["_like_rate"] = (v["likes"] / v["views"]) if (v.get("likes") is not None and v["views"]) else None
            vids_by_handle[h] = (med, vids)

    chosen_days = base_days
    candidates: list[dict[str, Any]] = []
    cr_by_handle = {r["handle"]: dict(r) for r in active_rows}

    def _gather_for_window(days: int, min_z: float | None, min_mult: float) -> list[dict[str, Any]]:
        cutoff = now - days * 86400
        raw: list[dict[str, Any]] = []
        for h, (med, vids) in vids_by_handle.items():
            cr = cr_by_handle[h]
            for v in vids:
                if v["created_ts"] < cutoff or v["views"] < 15_000:
                    continue
                if not v.get("likes_hidden") and v.get("_like_rate") is not None and v["_like_rate"] < 0.006:
                    continue
                mult = v["views"] / max(med, 1.0)
                z_sc = v.get("_z_score")
                if min_z is not None and (z_sc is None or z_sc < min_z):
                    continue
                if mult < min_mult:
                    continue
                ir = ((v.get("saves") or 0) + (v.get("shares") or 0)) / max(v["views"], 1)
                raw.append({
                    **v,
                    "archetype": cr["category_tag"] or default_arch,
                    "followers": cr["followers"] or 0,
                    "median_views": int(round(med)),
                    "x_median": round(mult, 2),
                    "z_score": z_sc,
                    "intent_pct": round(ir * 100, 2),
                })
        if require_2sigma:
            raw.sort(key=lambda x: (x["z_score"] or 0.0, x["intent_pct"], x["x_median"], x["views"]), reverse=True)
        else:
            raw.sort(key=lambda x: (x["x_median"], x["intent_pct"], x["views"]), reverse=True)
        counts: dict[str, int] = {}
        diverse: list[dict[str, Any]] = []
        for item in raw:
            h = item["handle"]
            if counts.get(h, 0) >= 3:
                continue
            counts[h] = counts.get(h, 0) + 1
            diverse.append(item)
        return diverse

    for days in windows:
        chosen_days = days
        diverse = _gather_for_window(days, min_z=2.0 if require_2sigma else None, min_mult=2.5)
        candidates = diverse
        if len(diverse) >= target_pool:
            break

    if require_2sigma and len(candidates) < target_pool:
        relaxed = _gather_for_window(chosen_days, min_z=1.85, min_mult=3.0)
        if len(relaxed) > len(candidates):
            candidates = relaxed

    return candidates, chosen_days


def _find_cached_mp4(post_id: str, handle: str) -> Path:
    existing = list(config.CLIPS_DIR.glob(f"*_{post_id}.mp4"))
    for p in existing:
        if p.exists() and p.stat().st_size > 20_000:
            return p
    return config.CLIPS_DIR / f"weekly_{handle}_{post_id}.mp4"


def _deterministic_hook_fallback(item: dict[str, Any]) -> dict[str, Any]:
    hook = (item.get("spoken_hook") or "").strip()
    low = hook.lower()
    if re.search(r"\bif i were\b", low):
        cat = "Role-Play Playbook"
        tmpl = "If I were your {role}, these are the {n} {nouns} I'd have you {verb} first"
    elif re.search(r"\b(stop|don'?t|never|quit|mistake|wasting)\b", low):
        cat = "Contrarian Warning"
        tmpl = "Stop {common_habit} — here is why {better_way} beats it for {audience}"
    elif re.search(r"\b(did you know|secret|shortcut|nobody talks|feature)\b", low):
        cat = "Shortcut / Hidden Trick"
        tmpl = "Did you know if you {action}, you get {unexpected_result} in {timeframe}?"
    elif re.search(r"\?$", hook.split(".")[0]):
        cat = "Hard Question / Hot Take"
        tmpl = "Is {topic} {bold_claim}? {answer}. Here is what {authority} actually shows: {open loop}"
    elif re.search(r"\b(\$|%|million|thousand|hundred|revenue|\d+x)\b", low):
        cat = "Proof / Number Reveal"
        tmpl = "Here is how {subject} hit {specific_number} without {common_assumption}"
    else:
        cat = "Direct Reframe / Callout"
        tmpl = "If you want {desired_outcome} without {pain_point}, do this {single_shift} first"

    return {
        "post_id": item["post_id"],
        "spoken_hook_clean": hook,
        "hook_category": cat,
        "template": tmpl,
        "creator_remix": f"Adapt this pattern around one concrete number or observation from {config.COHORT_LABEL}.",
        "recommended_style": "A",
        "_source": "fallback",
    }


def _classify_batch_with_llm(batch: list[dict[str, Any]]) -> list[dict[str, Any]]:
    payload = [
        {
            "post_id": x["post_id"],
            "archetype": x["archetype"],
            "spoken_hook": x["spoken_hook"],
            "transcript_head": x["transcript_head"][:450],
        }
        for x in batch
    ]
    banned = ", ".join(config.BANNED_WORDS) or "none"
    prompt = (
        "Output ONLY a raw RFC-8259 JSON array starting with '[' and ending with ']'. No markdown fences.\n\n"
        f"You are analyzing REAL spoken transcripts (via Whisper) of {config.COHORT_LABEL} creators to extract reusable Mad-Libs hook formulas.\n"
        "Work strictly from the `spoken_hook` and `transcript_head` provided — never invent text from post hashtags.\n"
        f"Allowed `hook_category` values: {json.dumps(HOOK_CATEGORIES)}\n"
        'Allowed `recommended_style` values: ["A", "B", "C", "D"] '
        "(A=desk+proof card, B=raw+full-bleed screen flip, C=wide shoulders/walk + black pill, D=light UI canvas split).\n\n"
        f"Creator remix context: {config.REMIX_CONTEXT}\n"
        f"Banned words: {banned}\n\n"
        "For EACH item return a JSON object with exact keys:\n"
        "- post_id (string)\n"
        "- spoken_hook_clean (complete verbatim 1-2 spoken opening sentences ending cleanly at a sentence boundary)\n"
        "- hook_category (one exact string from HOOK_CATEGORIES)\n"
        "- template (crisp reusable Mad-Libs skeleton with descriptive `{slot}` placeholders)\n"
        "- creator_remix (1 natural spoken opener adapted for the creator's niche using the exact template structure)\n"
        "- recommended_style ('A', 'B', 'C', or 'D')\n\n"
        f"Items:\n{json.dumps(payload)}"
    )
    out, backend = llm.run_prompt(prompt, timeout=180)
    m = re.search(r"\[\s*\{.*\}\s*\]", out, re.S)
    if not m:
        raise ValueError(f"No JSON array in LLM output: {out[:200]}")
    parsed = json.loads(m.group(0))
    for row in parsed:
        if row.get("hook_category") not in HOOK_CATEGORIES:
            row["hook_category"] = HOOK_CATEGORIES[0]
        if row.get("recommended_style") not in ("A", "B", "C", "D"):
            row["recommended_style"] = "A"
        row["_source"] = backend
    return parsed


def _classify_and_generalize_hooks(items: list[dict[str, Any]]) -> tuple[dict[str, dict[str, Any]], int]:
    by_pid = {x["post_id"]: x for x in items}
    out: dict[str, dict[str, Any]] = {}
    llm_ok = 0

    batch_size = 10
    for i in range(0, len(items), batch_size):
        chunk = items[i : i + batch_size]
        try:
            rows = _classify_batch_with_llm(chunk)
            for row in rows:
                pid = str(row.get("post_id") or "")
                if pid in by_pid:
                    out[pid] = row
                    llm_ok += 1
        except Exception as exc:
            print(f"  [hook-classify batch {i//batch_size}] {exc}", flush=True)

    for pid, it in by_pid.items():
        if pid not in out:
            out[pid] = _deterministic_hook_fallback(it)

    return out, llm_ok


def run_weekly_monitor(
    con,
    *,
    date_str: str = "",
    skip_fetch: bool = False,
    require_2sigma: bool = False,
    lookback_days: int = 14,
    top_n: int = 20,
    workers: int = 3,
) -> dict[str, Any]:
    today = date_str or dt.date.today().isoformat()
    taste_profile = hookset_sync.fetch_taste_profile()
    muted_handles: set[str] = set()
    killed_post_ids: set[str] = set()
    if taste_profile:
        muted_handles = {
            str(h).strip().lstrip("@").lower()
            for h in (taste_profile.get("muted_handles") or [])
            if str(h).strip()
        }
        killed_post_ids = {
            str(pid).strip()
            for pid in (taste_profile.get("killed_post_ids") or [])
            if str(pid).strip()
        }

    active_rows = con.execute(
        "SELECT handle, category_tag, followers FROM creators WHERE platform='tiktok' AND status='active' ORDER BY COALESCE(followers, 0) DESC"
    ).fetchall()
    if muted_handles:
        active_rows = [
            r for r in active_rows
            if str(r["handle"]).strip().lstrip("@").lower() not in muted_handles
        ]
    default_arch = next(iter(config.ARCHETYPES.keys()), "storytime_commentary")
    targets = [(r["handle"], r["category_tag"] or default_arch) for r in active_rows]

    tt_res: dict[str, Any] = {"skipped": True}
    if not skip_fetch and targets:
        tt_res = tt_collector.ingest_handles(con, targets, n=25, workers=workers, timeout=60)
        con.execute(
            """
            UPDATE creators SET status='active'
            WHERE platform='tiktok' AND status IN ('refused', 'error', 'no_posts')
              AND handle IN (
                SELECT handle FROM posts WHERE platform='tiktok' AND format='video'
                GROUP BY handle HAVING COUNT(*) >= 8
              )
            """
        )
        con.commit()

    candidates, eff_days = _collect_candidates(
        con, active_rows, lookback_days, target_pool=max(top_n * 3, 50), require_2sigma=require_2sigma
    )
    if muted_handles or killed_post_ids:
        before_n = len(candidates)
        candidates = [
            c for c in candidates
            if str(c.get("handle") or "").strip().lstrip("@").lower() not in muted_handles
            and str(c.get("post_id") or "").strip() not in killed_post_ids
        ]
        dropped = before_n - len(candidates)
        if dropped > 0:
            print(f"[weekly] Taste profile excluded {dropped} muted/killed candidate(s).", flush=True)
    tx_cache = _load_tx_cache()

    out_dir = WEEKLY_DIR / today
    strips_dir = out_dir / "strips"
    strips_dir.mkdir(parents=True, exist_ok=True)

    verified: list[dict[str, Any]] = []
    accepted_per_creator: dict[str, int] = {}
    seen_hook_sigs: set[str] = set()
    skipped_non_spoken = 0

    print(f"[weekly] Candidate pool: {len(candidates)} breakouts (window={eff_days}d). Verifying spoken audio for top {top_n}...", flush=True)
    for cand in candidates:
        if len(verified) >= top_n:
            break
        h = cand["handle"]
        if accepted_per_creator.get(h, 0) >= 2:
            continue

        pid = cand["post_id"]
        cached = tx_cache.get(pid)
        mp4 = _find_cached_mp4(pid, h)

        if not cached or not cached.get("transcript_head"):
            try:
                teardown.download_clip(cand, mp4)
                meta = teardown.probe_video(mp4)
                tx = teardown.transcribe_clip(mp4)
                cached = {
                    "spoken_hook": tx["spoken_hook"],
                    "transcript_head": tx["transcript_head"],
                    "word_count": tx["word_count"],
                    "wpm": tx["wpm"],
                    "duration_s": meta["duration_s"],
                    "error": "",
                }
            except Exception as exc:
                cached = {"spoken_hook": "", "transcript_head": "", "word_count": 0, "wpm": 0, "duration_s": 0.0, "error": str(exc)[:140]}
            tx_cache[pid] = cached
            _save_tx_cache(tx_cache)

        wc = int(cached.get("word_count") or 0)
        wpm = int(cached.get("wpm") or 0)
        shook = (cached.get("spoken_hook") or "").strip()
        alpha_words = re.findall(r"[a-z]{2,}", shook.lower())
        alpha_all = re.findall(r"[a-z]+", shook.lower())
        repetitive_loop = len(alpha_all) >= 12 and (len(set(alpha_all[:20])) / min(len(alpha_all), 20)) < 0.45
        if wc < 12 or len(alpha_words) < 10 or wpm < 65 or repetitive_loop or not shook:
            skipped_non_spoken += 1
            continue

        hook_sig = " ".join(alpha_all[:8])
        if hook_sig and hook_sig in seen_hook_sigs:
            skipped_non_spoken += 1
            continue
        if hook_sig:
            seen_hook_sigs.add(hook_sig)

        item = {
            **cand,
            "spoken_hook": shook,
            "transcript_head": cached.get("transcript_head") or shook,
            "word_count": wc,
            "wpm": wpm,
            "duration_s": float(cached.get("duration_s") or 0.0),
            "mp4_path": str(mp4),
        }

        if len(verified) < 5 and mp4.exists():
            try:
                strip = strips_dir / f"{h}_{pid}.jpg"
                lbl = f"@{h} | {cand['views']:,} ({cand['x_median']}x) | {cand['intent_pct']}% saves+shares"
                teardown.build_contact_strip(mp4, strip, item["duration_s"], header_label=lbl)
                item["strip_rel"] = f"strips/{strip.name}"
            except Exception:
                pass

        accepted_per_creator[h] = accepted_per_creator.get(h, 0) + 1
        verified.append(item)

    hook_meta_by_pid, llm_classified = _classify_and_generalize_hooks(verified)

    enriched: list[dict[str, Any]] = []
    for idx, b in enumerate(verified, 1):
        hm = hook_meta_by_pid[b["post_id"]]
        spoken_clean = (hm.get("spoken_hook_clean") or b["spoken_hook"]).strip()
        enriched.append({
            "rank": idx,
            "post_id": b["post_id"],
            "handle": b["handle"],
            "archetype": b["archetype"],
            "followers": b["followers"],
            "views": b["views"],
            "median_views": b["median_views"],
            "x_median": b["x_median"],
            "z_score": b.get("z_score"),
            "intent_pct": b["intent_pct"],
            "duration_s": b["duration_s"],
            "word_count": b["word_count"],
            "wpm": b["wpm"],
            "spoken_hook": spoken_clean,
            "transcript_head": b["transcript_head"],
            "hook_category": hm["hook_category"],
            "template": hm["template"],
            "creator_remix": hm.get("creator_remix", ""),
            "recommended_style": hm["recommended_style"],
            "classification_source": hm.get("_source", "fallback"),
            "url": b["url"],
            "strip_rel": b.get("strip_rel", ""),
        })

    json_path = out_dir / "weekly_breakouts.json"
    md_path = out_dir / "weekly_breakouts.md"
    html_path = out_dir / "weekly_breakouts.html"

    json_path.write_text(json.dumps({
        "date": today,
        "effective_lookback_days": eff_days,
        "breakouts_in_window": len(candidates),
        "spoken_verified_count": len(enriched),
        "skipped_non_spoken": skipped_non_spoken,
        "llm_classified": llm_classified,
        "items": enriched,
    }, indent=2))

    md_lines = [
        f"# Rolling-{len(enriched)} Viral Breakouts & Hook Templates ({config.COHORT_LABEL}) — {today}",
        "",
        f"- **Lookback Window:** Last {eff_days} days across {len(active_rows)} active peers.",
        f"- **Audio Verification:** {len(enriched)} Whisper-verified spoken clips (`{skipped_non_spoken}` music-only/unavailable skipped). **Classified:** {llm_classified}/{len(enriched)}.",
        f"- **TikTok Refresh:** `{tt_res}`",
        "",
        "| # | Creator | Hook Family | Style | Views | ×Median | z | Saves+Shares | Template | Verbatim Spoken Hook | Watch |",
        "|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    cards_html = []
    for r in enriched:
        md_hook = r["spoken_hook"].replace("|", "\\|").replace("\n", " ")
        md_tmpl = r["template"].replace("|", "\\|").replace("\n", " ")
        z_disp = f"{r['z_score']:.2f}σ" if r.get("z_score") is not None else "—"
        md_lines.append(
            f"| {r['rank']} | `@{r['handle']}` | {r['hook_category']} | **Style {r['recommended_style']}** | {r['views']:,} | **{r['x_median']}×** | {z_disp} | {r['intent_pct']}% | `{md_tmpl}` | “{md_hook}” | [watch]({r['url']}) |"
        )
        img_tag = f'<img src="{html.escape(r["strip_rel"])}" alt="@{html.escape(r["handle"])}">' if r.get("strip_rel") else ""
        tmpl_html = re.sub(
            r"\{([^}]+)\}",
            lambda m: f'<span class="slot">{{{html.escape(m.group(1))}}}</span>',
            html.escape(r["template"]),
        )
        cards_html.append(f"""
        <div class="card">
          <div class="head">
            <div>
              <span class="badge">#{r['rank']} @{html.escape(r['handle'])}</span>
              <span class="pill">{html.escape(r['hook_category'])}</span>
              <span class="pill">Style {html.escape(r['recommended_style'])}</span>
            </div>
            <a href="{html.escape(r['url'])}" target="_blank">Watch ↗</a>
          </div>
          <div class="stats">{r['views']:,} views · <strong>{r['x_median']}× median</strong> · {z_disp} · {r['intent_pct']}% saves+shares · Audio: {r['word_count']} words ({r['wpm']} WPM)</div>
          <div class="tmpl">{tmpl_html}</div>
          {img_tag}
          <p class="hook"><strong>Verbatim Spoken Hook:</strong> “{html.escape(r['spoken_hook'])}”</p>
          <p class="remix"><strong>Niche Remix:</strong> “{html.escape(r['creator_remix'])}”</p>
        </div>""")

    md_path.write_text("\n".join(md_lines) + "\n")
    html_path.write_text(f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<title>Viral Breakouts — {html.escape(today)}</title>
<style>
  :root {{ --bg:#0F1014; --card:#171922; --line:#282C3A; --fg:#F4F5F8; --muted:#9EA4B8; --acc:#F4B740; }}
  * {{ box-sizing:border-box; }}
  body {{ margin:0; padding:28px 20px 56px; background:var(--bg); color:var(--fg); font-family:-apple-system,BlinkMacSystemFont,'Helvetica Neue',sans-serif; }}
  .wrap {{ max-width:1180px; margin:0 auto; }}
  h1 {{ margin:0 0 8px; font-size:26px; }}
  .lead {{ color:var(--muted); margin:0 0 22px; font-size:14px; }}
  .card {{ background:var(--card); border:1px solid var(--line); border-radius:14px; padding:16px; margin-bottom:16px; }}
  .head {{ display:flex; justify-content:space-between; align-items:center; gap:8px; margin-bottom:8px; flex-wrap:wrap; }}
  .badge {{ font-family:'SF Mono',Menlo,monospace; font-size:14px; font-weight:700; color:var(--acc); margin-right:8px; }}
  .pill {{ display:inline-block; padding:2px 8px; border-radius:6px; font-size:12px; background:#232736; border:1px solid var(--line); color:#D5DAE8; margin-right:6px; }}
  a {{ color:var(--acc); text-decoration:none; font-size:13px; font-weight:600; }}
  .stats {{ font-size:13px; color:#D5DAE8; margin-bottom:10px; }}
  .tmpl {{ background:#0D1017; border:1px solid #2A3248; border-radius:10px; padding:10px 12px; font-size:15px; font-weight:600; margin-bottom:10px; line-height:1.5; }}
  .slot {{ display:inline-block; background:#1E3A8A; color:#DBEAFE; padding:1px 6px; border-radius:5px; font-family:'SF Mono',Menlo,monospace; font-size:13px; }}
  img {{ width:100%; border-radius:8px; display:block; margin-bottom:10px; }}
  .hook {{ margin:0 0 6px; font-size:13px; color:#E5E7EB; line-height:1.45; }}
  .remix {{ margin:0; font-size:13px; color:var(--muted); line-height:1.45; }}
</style></head>
<body><div class="wrap">
  <h1>Viral Breakouts — {html.escape(today)}</h1>
  <p class="lead">{len(enriched)} Whisper-verified spoken hooks (last {eff_days}d) with reusable {{slot}} templates.</p>
  {"".join(cards_html)}
</div></body></html>""")

    return {
        "date": today,
        "effective_lookback_days": eff_days,
        "breakouts_found": len(candidates),
        "spoken_verified_count": len(enriched),
        "skipped_non_spoken": skipped_non_spoken,
        "llm_classified": llm_classified,
        "top_count": len(enriched),
        "json_path": str(json_path),
        "md_path": str(md_path),
        "html_path": str(html_path),
    }
