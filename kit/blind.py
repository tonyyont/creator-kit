"""Strictly blinded multimodal teardown & labeling across 1:1 outlier/control pairs."""
from __future__ import annotations

import json
import random
import re
import time
from typing import Any

from kit import config, llm, teardown

BLIND_STRIPS_DIR = config.BLIND_STRIPS_DIR

SCHEMA_ENUMS = {
    "hook_type": [
        "contrarian_warning",
        "show_and_tell_artifact",
        "curiosity_gap",
        "concrete_number_result",
        "personal_story",
        "how_to_process",
    ],
    "frame0_visual": [
        "talking_head_desk",
        "talking_head_lifestyle",
        "split_screen_demo",
        "screen_or_prop_first",
        "faceless_or_montage",
    ],
    "pace_bucket": ["fast_cuts", "restrained", "single_take"],
    "duration_bucket": ["short_under_40s", "mid_40_75s", "long_over_75s"],
    "audience_fit": ["high", "medium", "low"],
    "best_style_template": ["A", "B", "C", "D"],
}


def select_paired_sample(con, max_pairs: int = 24) -> list[dict[str, Any]]:
    rows = [
        dict(r)
        for r in con.execute(
            """
            SELECT op.*, c.category_tag, c.followers
            FROM outlier_pairs op
            JOIN creators c ON op.platform=c.platform AND op.handle=c.handle
            WHERE op.platform='tiktok'
            ORDER BY (COALESCE(op.z_score, 0) + COALESCE(op.intent_rate, 0) * 40.0) DESC
            """
        ).fetchall()
    ]
    default_arch = next(iter(config.ARCHETYPES.keys()), "storytime_commentary")
    by_arch: dict[str, list[dict[str, Any]]] = {}
    for r in rows:
        by_arch.setdefault(r.get("category_tag") or default_arch, []).append(r)

    picked: list[dict[str, Any]] = []
    per_creator: dict[str, int] = {}
    while len(picked) < max_pairs and any(by_arch.values()):
        for arch in list(by_arch.keys()):
            bucket = by_arch[arch]
            while bucket:
                cand = bucket.pop(0)
                h = cand["handle"]
                if per_creator.get(h, 0) >= 2:
                    continue
                per_creator[h] = per_creator.get(h, 0) + 1
                picked.append(cand)
                break
            if len(picked) >= max_pairs:
                break
    return picked


def prepare_blind_items(con, max_pairs: int = 24, seed: int = 42) -> list[dict[str, Any]]:
    BLIND_STRIPS_DIR.mkdir(parents=True, exist_ok=True)
    pairs = select_paired_sample(con, max_pairs=max_pairs)
    raw_items: list[dict[str, Any]] = []

    for pair in pairs:
        for role_col in ("outlier_post_id", "control_post_id"):
            pid = pair[role_col]
            post = con.execute("SELECT * FROM posts WHERE platform='tiktok' AND post_id=?", (pid,)).fetchone()
            if not post:
                continue
            pdict = dict(post)
            mp4 = config.CLIPS_DIR / f"blind_{pdict['handle']}_{pid}.mp4"
            strip = BLIND_STRIPS_DIR / f"{pid}.jpg"
            existing = list(config.CLIPS_DIR.glob(f"*_{pid}.mp4"))
            if existing:
                mp4 = existing[0]
            try:
                info = teardown.analyze_clip(pdict, mp4, strip, header_label=f"POST {pid}")
                raw_items.append({
                    "post_id": pid,
                    "handle": pdict["handle"],
                    "duration_s": info["duration_s"],
                    "cut_count": info["cut_count"],
                    "avg_shot_len_s": info["avg_shot_len_s"],
                    "wpm": info["wpm"],
                    "spoken_hook": info["spoken_hook"][:240],
                    "transcript": info["text"][:1000],
                    "caption": (pdict.get("caption") or "")[:240],
                })
            except Exception as exc:
                print(f"  [blind skip] {pdict['handle']} {pid}: {exc}", flush=True)

    rng = random.Random(seed)
    rng.shuffle(raw_items)
    blind_items = [{"blind_id": f"B{i:03d}", **it} for i, it in enumerate(raw_items, 1)]
    (BLIND_STRIPS_DIR / "blind_manifest_stripped.json").write_text(
        json.dumps([{k: v for k, v in x.items() if k not in ("handle",)} for x in blind_items], indent=2)
    )
    return blind_items


def _deterministic_fallback_label(it: dict[str, Any]) -> dict[str, Any]:
    txt = f"{it['spoken_hook']} {it['caption']} {it['transcript']}".lower()
    dur = float(it.get("duration_s") or 45.0)
    avg_shot = float(it.get("avg_shot_len_s") or 6.0)

    if any(k in txt for k in ("stop ", "don't ", "never ", "mistake", "killing", "wrong", "dead")):
        hook = "contrarian_warning"
    elif re.search(r"\b\d+[kmb%x$]|\$\d+", txt):
        hook = "concrete_number_result"
    elif any(k in txt for k in ("this is", "look at", "i built", "repo", "app", "test")):
        hook = "show_and_tell_artifact"
    elif any(k in txt for k in ("how to", "step", "guide", "framework")):
        hook = "how_to_process"
    elif any(k in txt for k in ("i was", "my ", "when i", "rejected", "learned")):
        hook = "personal_story"
    else:
        hook = "curiosity_gap"

    pace = "fast_cuts" if avg_shot < 3.5 else ("restrained" if avg_shot <= 10.0 else "single_take")
    d_bkt = "short_under_40s" if dur < 40.0 else ("mid_40_75s" if dur <= 75.0 else "long_over_75s")
    early_proof = bool(
        re.search(r"\b(this is|look|app|screen|chart|dollar|\$\d+|\d+%)\b", it["spoken_hook"].lower())
        or avg_shot <= 7.0
    )
    f0 = (
        "split_screen_demo"
        if any(k in txt for k in ("diagram", "chart", "screen", "breakdown"))
        else ("talking_head_lifestyle" if any(k in txt for k in ("walk", "street", "coffee")) else "talking_head_desk")
    )
    style = "D" if f0 == "split_screen_demo" else ("B" if early_proof and pace == "restrained" else ("C" if pace == "single_take" else "A"))

    return {
        "blind_id": it["blind_id"],
        "hook_type": hook,
        "frame0_visual": f0,
        "early_proof_under_5s": early_proof,
        "pace_bucket": pace,
        "duration_bucket": d_bkt,
        "audience_fit": "high",
        "best_style_template": style,
    }


def _llm_label_batch(batch: list[dict[str, Any]]) -> list[dict[str, Any]]:
    stripped = [
        {
            "blind_id": x["blind_id"],
            "duration_s": x["duration_s"],
            "cut_count": x["cut_count"],
            "avg_shot_len_s": x["avg_shot_len_s"],
            "wpm": x["wpm"],
            "spoken_hook": x["spoken_hook"],
            "transcript_head": x["transcript"][:420],
            "caption": x["caption"][:160],
        }
        for x in batch
    ]
    prompt = (
        "Output ONLY a raw RFC-8259 JSON array starting with '[' and ending with ']'. No markdown fences.\n"
        f"You are blindly labeling short-form videos for {config.COHORT_LABEL} (target audience: {config.CREATOR_AUDIENCE}). "
        "Zero view counts or outlier labels are provided.\n"
        "Return one JSON object per item with exact keys:\n"
        "- blind_id (string)\n"
        f"- hook_type: one of {SCHEMA_ENUMS['hook_type']}\n"
        f"- frame0_visual: one of {SCHEMA_ENUMS['frame0_visual']}\n"
        "- early_proof_under_5s: boolean\n"
        f"- pace_bucket: one of {SCHEMA_ENUMS['pace_bucket']}\n"
        f"- duration_bucket: one of {SCHEMA_ENUMS['duration_bucket']}\n"
        f"- audience_fit: one of {SCHEMA_ENUMS['audience_fit']}\n"
        f"- best_style_template: one of {SCHEMA_ENUMS['best_style_template']} (A=desk+proof card, B=raw+fullbleed proof, C=single-take+pill, D=split screen educational)\n\n"
        f"Items:\n{json.dumps(stripped)}"
    )
    out, _ = llm.run_prompt(prompt, timeout=120)
    m = re.search(r"\[\s*\{.*\}\s*\]", out, re.S)
    if not m:
        raise ValueError(f"No JSON array in LLM output: {out[:200]}")
    return json.loads(m.group(0))


def run_blind_labeling(con, max_pairs: int = 24) -> dict[str, Any]:
    items = prepare_blind_items(con, max_pairs=max_pairs)
    by_bid = {x["blind_id"]: x for x in items}
    labels_by_bid: dict[str, dict[str, Any]] = {}

    batch_size = 16
    used_llm = 0
    for i in range(0, len(items), batch_size):
        chunk = items[i : i + batch_size]
        try:
            res = _llm_label_batch(chunk)
            for row in res:
                bid = row.get("blind_id")
                if bid in by_bid:
                    labels_by_bid[bid] = row
                    used_llm += 1
        except Exception as exc:
            print(f"  [blind llm fallback] {exc}", flush=True)

    for bid, it in by_bid.items():
        if bid not in labels_by_bid:
            labels_by_bid[bid] = _deterministic_fallback_label(it)

    now = time.time()
    con.execute("DELETE FROM blind_labels WHERE platform='tiktok'")
    for bid, lbl in labels_by_bid.items():
        it = by_bid[bid]
        payload = {
            **lbl,
            "duration_s": it["duration_s"],
            "cut_count": it["cut_count"],
            "avg_shot_len_s": it["avg_shot_len_s"],
            "wpm": it["wpm"],
            "spoken_hook": it["spoken_hook"],
        }
        con.execute(
            "INSERT OR REPLACE INTO blind_labels (blind_id, post_id, platform, labels_json, labeled_ts) VALUES (?, ?, 'tiktok', ?, ?)",
            (bid, it["post_id"], json.dumps(payload), now),
        )
    con.commit()
    return {
        "clips_labeled": len(labels_by_bid),
        "llm_labeled": used_llm,
        "fallback_labeled": len(labels_by_bid) - used_llm,
    }
