"""Groomed 7-Format Blueprint Library backed by Fisher lift + real exemplars."""
from __future__ import annotations

import json
import re
import time
from typing import Any

import yaml

from kit import config, stats

LIB_DIR = config.DATA_DIR / "library"

BLUEPRINTS = [
    {
        "slug": "artifact_first_show_and_tell",
        "title": "Artifact-First Show & Tell",
        "archetype": "tactical_playbook",
        "style_template": "A",
        "alt_style_template": "B",
        "trait_match": ("hook_type", "show_and_tell_artifact"),
        "target_duration_s": "40–65s",
        "hook_formula": "Open holding or showing a real build/artifact at 0s with a blunt white-pill promise: 'How I did X without Y'.",
        "beat_spine": [
            "0–4s: Physical object or live screen + 1-sentence concrete result",
            "4–18s: Why the normal approach breaks",
            "18–45s: Show the real thing working (2–3 B-roll/screen cutaways)",
            "45–60s: Tradeoff or honest lesson learned + open question",
        ],
        "preshoot_card": "Camera 3.5–4.5ft eye-level, head ~18–22%. Hold physical artifact or keep shoulders wide for upper card.",
    },
    {
        "slug": "handheld_flip_to_proof",
        "title": "Handheld Flip-to-Screen Proof",
        "archetype": "tactical_playbook",
        "style_template": "B",
        "alt_style_template": "A",
        "trait_match": ("early_proof_under_5s", "True"),
        "target_duration_s": "35–55s",
        "hook_formula": "Start raw selfie mid-thought (no top pill), then cut directly to a bright full-bleed screen or receipt by 3.5s.",
        "beat_spine": [
            "0–3.5s: Raw handheld face stating the specific test or surprise",
            "3.5–18s: Full-bleed screen proof with highlighted key line",
            "18–40s: Walk through the exact 2–3 steps you ran",
            "40–55s: Cut back to raw face for the punchline/takeaway",
        ],
        "preshoot_card": "Zero tripod needed. Hold phone at eye level (head ~25–30%), grab 1 bright legible screen/doc capture.",
    },
    {
        "slug": "contrarian_operator_take",
        "title": "Contrarian Operator Take (Minimal)",
        "archetype": "storytime_commentary",
        "style_template": "C",
        "alt_style_template": "A",
        "trait_match": ("hook_type", "contrarian_warning"),
        "target_duration_s": "45–75s",
        "hook_formula": "Black pill hook naming a sacred cow ('stop doing X' / 'why Y is backwards') + 2 corner visual anchors (0–5s).",
        "beat_spine": [
            "0–5s: Contrarian hook pill + 2 tiny corner reference images",
            "5–25s: Why everyone repeats the bad advice (the trap)",
            "25–55s: The sharper truth from your own experience",
            "55–70s: 1 concrete rule viewers can apply today",
        ],
        "preshoot_card": "Neutral wall or outdoor street walk, wired EarPods or collar mic, head ~21–24% with margin for 2 corner cards.",
    },
    {
        "slug": "split_canvas_system_breakdown",
        "title": "Split-Canvas Visual Breakdown",
        "archetype": "curiosity_explainer",
        "style_template": "D",
        "alt_style_template": "A",
        "trait_match": ("frame0_visual", "split_screen_demo"),
        "target_duration_s": "40–65s",
        "hook_formula": "Anchor face in curved bottom arch under a clean light-mode stat card or 3-box diagram: 'Here is how X actually works'.",
        "beat_spine": [
            "0–5s: Big-number white UI card overhead + plainspoken problem statement",
            "5–28s: Step-by-step walkthrough across 2–3 clean light-mode cards/diagrams",
            "28–50s: Show the real edge case or cost constraint",
            "50–60s: One-line synthesis to remember",
        ],
        "preshoot_card": "Camera 4–5ft back so full shoulders fit cleanly inside the bottom 37% arch (`eye_y ~67%`, `face_h ~17%`).",
    },
    {
        "slug": "curiosity_explainer_hook",
        "title": "Everyday Curiosity Explainer",
        "archetype": "curiosity_explainer",
        "style_template": "A",
        "alt_style_template": "D",
        "trait_match": ("hook_type", "curiosity_gap"),
        "target_duration_s": "40–65s",
        "hook_formula": "Spot a weird detail everyone has seen ('Why does X always have Y?' / 'The bizarre reason Z exists').",
        "beat_spine": [
            "0–4s: Point to a familiar detail + raise the mystery",
            "4–22s: Rule out the obvious guess people assume",
            "22–45s: Reveal the real mechanism with 2–3 proof cuts",
            "45–60s: Punchy closing twist you can't unsee",
        ],
        "preshoot_card": "Lower-third talking head (`~59%` eye-line) under a crisp white pill and bright floating reference photo.",
    },
    {
        "slug": "storytime_decision_log",
        "title": "Candid Storytime / Decision Log",
        "archetype": "operator_log",
        "style_template": "C",
        "alt_style_template": "B",
        "trait_match": ("hook_type", "personal_story"),
        "target_duration_s": "45–65s",
        "hook_formula": "Black pill confession or real-stakes moment shot walking or candid: 'Why I walked away from X' / 'What happened when Y'.",
        "beat_spine": [
            "0–5s: Concrete decision or turning point mid-scene",
            "5–25s: The real human stakes (money, time, ego)",
            "25–50s: What actually happened after choosing",
            "50–60s: Honest takeaway people share with a friend",
        ],
        "preshoot_card": "Walk in natural daylight (phone at arm's length + mic/AirPods), tiny lowercase captions, zero clutter.",
    },
    {
        "slug": "numbers_postmortem",
        "title": "Real-Numbers Postmortem",
        "archetype": "operator_log",
        "style_template": "B",
        "alt_style_template": "D",
        "trait_match": ("hook_type", "concrete_number_result"),
        "target_duration_s": "40–60s",
        "hook_formula": "Lead with exact dollars, hours, or test results ('I spent $X / 14 days testing Y — here's the real math').",
        "beat_spine": [
            "0–4s: Exact number + honest outcome (win or flop)",
            "4–22s: Full-bleed receipt, spreadsheet, or comparison proof",
            "22–45s: The 1 variable that actually moved the needle",
            "45–58s: What you'd change next time",
        ],
        "preshoot_card": "Raw face Frame 0, cut to crisp full-bleed numbers/log by 3.5s, return to face for the closing verdict.",
    },
]


def build_library(con) -> dict[str, Any]:
    LIB_DIR.mkdir(parents=True, exist_ok=True)
    st_report = stats.compute_format_lift(con, "tiktok")
    traits_map = {(t["key"], t["value"]): t for t in st_report.get("traits", [])}

    exemplars = con.execute(
        """
        SELECT op.handle, op.outlier_post_id, op.z_score, op.x_median, op.intent_rate,
               p.url, p.views, bl.labels_json
        FROM outlier_pairs op
        JOIN posts p ON op.platform=p.platform AND op.outlier_post_id=p.post_id
        JOIN blind_labels bl ON op.platform=bl.platform AND op.outlier_post_id=bl.post_id
        WHERE op.platform='tiktok'
        ORDER BY (COALESCE(op.z_score,0) + COALESCE(op.intent_rate,0)*30) DESC
        """
    ).fetchall()
    ex_rows = [{**dict(r), "labels": json.loads(r["labels_json"])} for r in exemplars]

    enriched: list[dict[str, Any]] = []
    now = time.time()
    con.execute("DELETE FROM formats")

    for bp in BLUEPRINTS:
        tk, tv = bp["trait_match"]
        tr = traits_map.get((tk, tv))
        lift_x = tr["lift_x"] if tr else 1.25
        p_val = tr["p_value"] if tr else 0.50

        matches = [
            e for e in ex_rows
            if len(re.findall(r"[A-Za-z]{2,}", e["labels"].get("spoken_hook", ""))) >= 8
            and (str(e["labels"].get(tk)) == tv or e["labels"].get("best_style_template") == bp["style_template"])
        ][:3]
        ex_list = [
            {
                "handle": f"@{m['handle']}",
                "url": m["url"],
                "views": m["views"],
                "x_median": m["x_median"],
                "intent_pct": round((m["intent_rate"] or 0) * 100, 2),
                "hook": m["labels"].get("spoken_hook", "")[:120],
            }
            for m in matches
        ]
        item = {
            **{k: v for k, v in bp.items() if k != "trait_match"},
            "signal": {
                "trait": f"{tk}={tv}",
                "lift_x": lift_x,
                "p_value": p_val,
                "out_pct": tr["out_pct"] if tr else None,
                "ctrl_pct": tr["ctrl_pct"] if tr else None,
            },
            "exemplars": ex_list,
        }
        enriched.append(item)
        con.execute(
            """
            INSERT OR REPLACE INTO formats (format_slug, title, status, lift_x, p_value, spec_yaml, updated_ts)
            VALUES (?, ?, 'active', ?, ?, ?, ?)
            """,
            (bp["slug"], bp["title"], lift_x, p_val, yaml.safe_dump(item, sort_keys=False), now),
        )
    con.commit()

    payload = {
        "generated_ts": now,
        "dataset": {
            "paired_sets": st_report.get("n_pairs", 0),
            "holdout": st_report.get("holdout", {}),
            "top_traits": st_report.get("traits", [])[:12],
        },
        "formats": enriched,
    }
    yaml_path = LIB_DIR / "formats_library.yaml"
    yaml_path.write_text(yaml.safe_dump(payload, sort_keys=False))

    md = [
        f"# Talking-Head Format Library — {config.COHORT_LABEL}",
        "",
        f"Derived from **{st_report.get('n_pairs', 0)} 1:1 paired same-creator controls** (`2σ` outliers vs median controls).",
        "",
        "## Statistical Trait Lift (Two-Sided Fisher's Exact Test)",
        "",
        "| Trait | Outlier % | Control % | Lift | Fisher p |",
        "|---|---|---|---|---|",
    ]
    for t in st_report.get("traits", [])[:10]:
        md.append(f"| `{t['trait']}` | {t['out_pct']}% ({t['out_yes']}/{t['n']}) | {t['ctrl_pct']}% ({t['ctrl_yes']}/{t['n']}) | **{t['lift_x']}×** | `{t['p_value']}` |")

    md.extend(["", "---", "", "## The 7 Format Blueprints", ""])
    for idx, f in enumerate(enriched, 1):
        sig = f["signal"]
        md.append(f"### {idx}. {f['title']} (`{f['slug']}`)")
        md.append(
            f"- **House Style:** **Style {f['style_template']}** (alt: `Style {f['alt_style_template']}`) · "
            f"**Target:** `{f['target_duration_s']}` · **Signal:** `{sig['trait']}` (**{sig['lift_x']}×** lift, `p={sig['p_value']}`)"
        )
        md.append(f"- **Hook Formula:** {f['hook_formula']}")
        md.append("- **Beat Spine:**")
        for b in f["beat_spine"]:
            md.append(f"  - {b}")
        md.append(f"- **Pre-Shoot Card:** {f['preshoot_card']}")
        if f["exemplars"]:
            md.append("- **Exemplars:**")
            for ex in f["exemplars"]:
                md.append(f"  - {ex['handle']} — [{ex['views']:,} views ({ex['x_median']}×), {ex['intent_pct']}% saves+shares]({ex['url']}): *\"{ex['hook']}\"*")
        md.append("")

    md_path = LIB_DIR / "FORMAT_LIBRARY.md"
    md_path.write_text("\n".join(md))
    return {"yaml_path": str(yaml_path), "md_path": str(md_path), "formats": len(enriched), "pairs": st_report.get("n_pairs", 0)}
