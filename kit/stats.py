"""Unblinded statistical lift (Fisher exact test) & temporal holdout check."""
from __future__ import annotations

import json
import sqlite3
from typing import Any

from scipy.stats import fisher_exact


def compute_format_lift(con: sqlite3.Connection, platform: str = "tiktok") -> dict[str, Any]:
    pairs = [
        dict(r)
        for r in con.execute(
            "SELECT * FROM outlier_pairs WHERE platform=? ORDER BY created_ts ASC",
            (platform,),
        ).fetchall()
    ]
    labels_raw = {
        r["post_id"]: json.loads(r["labels_json"])
        for r in con.execute("SELECT post_id, labels_json FROM blind_labels WHERE platform=?", (platform,)).fetchall()
    }

    labeled_pairs = [
        p for p in pairs if p["outlier_post_id"] in labels_raw and p["control_post_id"] in labels_raw
    ]
    if not labeled_pairs:
        return {"n_pairs": 0, "traits": [], "holdout": {}}

    split_idx = max(1, int(len(labeled_pairs) * 0.75))
    train_pairs = labeled_pairs[:split_idx]
    holdout_pairs = labeled_pairs[split_idx:]

    def _collect_traits(subset: list[dict[str, Any]]) -> list[dict[str, Any]]:
        out_feats = [labels_raw[p["outlier_post_id"]] for p in subset]
        ctrl_feats = [labels_raw[p["control_post_id"]] for p in subset]
        n = len(subset)
        trait_keys = [
            ("hook_type", None),
            ("frame0_visual", None),
            ("early_proof_under_5s", [True]),
            ("pace_bucket", None),
            ("duration_bucket", None),
            ("audience_fit", ["high"]),
            ("builder_audience_fit", ["high"]),
            ("best_style_template", None),
        ]
        results = []
        for key, fixed_vals in trait_keys:
            vals = fixed_vals or sorted({f.get(key) for f in out_feats + ctrl_feats if f.get(key) is not None})
            for v in vals:
                o_yes = sum(1 for f in out_feats if f.get(key) == v)
                o_no = n - o_yes
                c_yes = sum(1 for f in ctrl_feats if f.get(key) == v)
                c_no = n - c_yes
                if o_yes + c_yes < 3:
                    continue
                _, pval = fisher_exact([[o_yes, o_no], [c_yes, c_no]], alternative="two-sided")
                o_pct = o_yes / n
                c_pct = c_yes / n
                lift = round(o_pct / max(c_pct, 0.04), 2)
                results.append({
                    "trait": f"{key}={v}",
                    "key": key,
                    "value": str(v),
                    "out_yes": o_yes,
                    "ctrl_yes": c_yes,
                    "n": n,
                    "out_pct": round(o_pct * 100, 1),
                    "ctrl_pct": round(c_pct * 100, 1),
                    "lift_x": lift,
                    "p_value": round(float(pval), 4),
                })
        results.sort(key=lambda r: (r["p_value"], -r["lift_x"]))
        return results

    all_traits = _collect_traits(labeled_pairs)
    train_traits = _collect_traits(train_pairs)
    winning_keys = {(t["key"], t["value"]) for t in train_traits if t["lift_x"] >= 1.35}
    holdout_stats: dict[str, Any] = {"n_holdout_pairs": len(holdout_pairs)}
    if holdout_pairs and winning_keys:
        out_hits = sum(
            1
            for p in holdout_pairs
            if any(str(labels_raw[p["outlier_post_id"]].get(k)) == v for k, v in winning_keys)
        )
        ctrl_hits = sum(
            1
            for p in holdout_pairs
            if any(str(labels_raw[p["control_post_id"]].get(k)) == v for k, v in winning_keys)
        )
        holdout_stats.update({
            "train_winning_traits": [f"{k}={v}" for k, v in sorted(winning_keys)],
            "holdout_outlier_hit_rate": round(out_hits / len(holdout_pairs) * 100, 1),
            "holdout_control_hit_rate": round(ctrl_hits / len(holdout_pairs) * 100, 1),
        })

    return {
        "n_pairs": len(labeled_pairs),
        "traits": all_traits,
        "holdout": holdout_stats,
    }
