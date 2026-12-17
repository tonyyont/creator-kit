"""Pillar 2: 9-Rule Loop Ledger mechanical linter + HTML audit sheet renderer."""
from __future__ import annotations

import html
import json
import re
from pathlib import Path
from typing import Any

LOOP_TYPES = {"gap", "stakes", "contradiction", "countdown", "callback"}
NONE_VALUES = {"", "none", "null", "nothing", "n/a"}


def _is_none(val: Any) -> bool:
    if val is None:
        return True
    if isinstance(val, list):
        return len(val) == 0
    return str(val).strip().lower() in NONE_VALUES


def _split_loop_ids(val: Any) -> list[str]:
    if val is None:
        return []
    if isinstance(val, list):
        items = [str(x).strip() for x in val]
    else:
        items = [x.strip() for x in re.split(r"[,;/]+", str(val))]
    return [x for x in items if x.lower() not in NONE_VALUES]


def lint_ledger(ledger: dict[str, Any]) -> dict[str, Any]:
    """Validate a Loop Ledger JSON against mechanical Rules 1, 2, 3, 4, 7, 8, and 9."""
    rows = ledger.get("rows") or []
    violations: list[dict[str, Any]] = []
    if not rows:
        return {
            "pass": False,
            "score": 0,
            "total_lines": 0,
            "violations": [{"rule": 1, "line": 0, "message": "Ledger has no rows."}],
            "loop_graph": [],
            "active_loops_per_line": [],
        }

    total = len(rows)
    open_loops: dict[str, int] = {}
    loop_spans: dict[str, dict[str, Any]] = {}
    active_per_line: list[dict[str, Any]] = []
    spine_id = str(ledger.get("spine_id") or "S").strip()
    spine_closed_at: int | None = None
    last_is_cta = bool(rows[-1].get("is_cta"))

    for idx, row in enumerate(rows, 1):
        line_num = int(row.get("line_num") or idx)
        text = str(row.get("text") or "").strip()
        tells = str(row.get("tells") or "").strip()
        closes = _split_loop_ids(row.get("closes"))
        opens = _split_loop_ids(row.get("opens"))
        is_cta = bool(row.get("is_cta"))

        if not text:
            violations.append({"rule": 4, "line": line_num, "message": "Empty spoken line."})

        # Rule 1: Sentence 1 opens the spine
        if idx == 1:
            if not opens:
                violations.append({"rule": 1, "line": line_num, "message": "Sentence 1 must open the Spine loop."})
            elif spine_id not in opens and all(not o.upper().startswith("S") for o in opens):
                # Accept first loop as spine if spine_id wasn't explicitly 'S', but warn if unclear
                spine_id = opens[0]

        # Rule 4: No zero-loop sentences (unless CTA)
        if not is_cta and not closes and not opens:
            violations.append({
                "rule": 4,
                "line": line_num,
                "message": f"Zero-loop sentence (closes nothing and opens nothing): \"{text}\"",
            })

        # Rule 2: Every sentence after the first closes a prior loop (except pure callbacks or intentional multi-thread starts? Enforce strict closes!)
        if idx > 1 and not is_cta and not closes:
            violations.append({
                "rule": 2,
                "line": line_num,
                "message": "Sentence after line 1 closes no prior loop (breaks the chain).",
            })

        # Close loops
        for cid in closes:
            if cid in open_loops:
                loop_spans[cid]["closed_line"] = line_num
                del open_loops[cid]
            if cid == spine_id and spine_closed_at is None:
                spine_closed_at = line_num

        # Rule 9 (empirical Dec 16 rule): Never close/spoil the spine before 65% of runtime/lines
        if spine_closed_at == line_num and total >= 5:
            pct = line_num / total
            if pct < 0.65:
                violations.append({
                    "rule": 9,
                    "line": line_num,
                    "message": f"Spine closed too early at line {line_num}/{total} ({pct:.0%} < 65%). Causes mid-video cliff.",
                })

        # Rule 3: Every sentence before the final payoff/CTA opens a loop
        payoff_cutoff = total - 1 if last_is_cta else total
        if not is_cta and idx < payoff_cutoff and not opens:
            violations.append({
                "rule": 3,
                "line": line_num,
                "message": "Pre-CTA sentence opens no new loop (gives viewer an exit).",
            })

        # Open loops
        for oid in opens:
            if oid not in open_loops:
                open_loops[oid] = line_num
            if oid not in loop_spans:
                loop_spans[oid] = {
                    "loop_id": oid,
                    "opened_line": line_num,
                    "closed_line": None,
                    "question": str(row.get("viewer_question") or tells),
                    "loop_type": str(row.get("loop_type") or ""),
                }

        # Rule 7: Never close everything before the end (non-CTA lines before final payoff must keep >= 1 loop open)
        if not is_cta and idx < total - 1 and len(open_loops) == 0:
            violations.append({
                "rule": 7,
                "line": line_num,
                "message": "All loops closed before the end of the script; keep a second background loop open behind the spine.",
            })

        active_per_line.append({
            "line_num": line_num,
            "active_count": len(open_loops),
            "active_loops": sorted(open_loops.keys()),
        })

    # Rule 8: Close every loop you open
    if open_loops:
        for oid, opened_at in sorted(open_loops.items()):
            violations.append({
                "rule": 8,
                "line": opened_at,
                "message": f"Unclosed loop '{oid}' opened at line {opened_at} and never resolved by the end.",
            })

    score = max(0, 100 - len(violations) * 15)
    return {
        "pass": len(violations) == 0,
        "score": score,
        "total_lines": total,
        "spine_id": spine_id,
        "spine_closed_line": spine_closed_at,
        "zero_loop_lines": sum(1 for v in violations if v["rule"] == 4),
        "violations": violations,
        "loop_graph": list(loop_spans.values()),
        "active_loops_per_line": active_per_line,
    }


def render_audit_html(ledger: dict[str, Any], report: dict[str, Any], out_path: Path) -> Path:
    """Render visual Loop Ledger audit sheet HTML."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    v_by_line: dict[int, list[dict[str, Any]]] = {}
    for v in report["violations"]:
        v_by_line.setdefault(int(v["line"]), []).append(v)

    active_map = {a["line_num"]: a["active_loops"] for a in report["active_loops_per_line"]}
    rows_html = []
    for idx, row in enumerate(ledger.get("rows") or [], 1):
        ln = int(row.get("line_num") or idx)
        errs = v_by_line.get(ln, [])
        err_badges = "".join(f'<div class="err">Rule {e["rule"]}: {html.escape(e["message"])}</div>' for e in errs)
        act = "".join(f'<span class="pill">{html.escape(a)}</span>' for a in active_map.get(ln, [])) or '<span class="muted">none</span>'
        rows_html.append(f"""
        <tr class="{'bad-row' if errs else ''}">
          <td><strong>{ln}</strong></td>
          <td><div>{html.escape(str(row.get('text', '')))}</div>{err_badges}</td>
          <td>{html.escape(str(row.get('tells', '')))}</td>
          <td><code>{html.escape(', '.join(_split_loop_ids(row.get('closes'))) or '—')}</code></td>
          <td><code>{html.escape(', '.join(_split_loop_ids(row.get('opens'))) or '—')}</code></td>
          <td>{html.escape(str(row.get('viewer_question', '')))}</td>
          <td>{act}</td>
        </tr>""")

    status_badge = '<span class="ok">PASS · 0 VIOLATIONS</span>' if report["pass"] else f'<span class="fail">FAIL · {len(report["violations"])} VIOLATIONS</span>'
    doc = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>Loop Ledger Audit — {html.escape(str(ledger.get('title', 'Script')))}</title>
<style>
  body {{ margin:0; padding:28px 20px 56px; background:#0b0d12; color:#f3f5fa; font-family:-apple-system,BlinkMacSystemFont,'Helvetica Neue',sans-serif; }}
  .wrap {{ max-width:1280px; margin:0 auto; }}
  .head {{ display:flex; justify-content:space-between; align-items:center; gap:12px; flex-wrap:wrap; margin-bottom:18px; }}
  .ok {{ background:rgba(16,185,129,0.18); color:#6ee7b7; border:1px solid rgba(16,185,129,0.5); padding:6px 12px; border-radius:8px; font-weight:700; font-size:13px; }}
  .fail {{ background:rgba(244,63,94,0.18); color:#fda4af; border:1px solid rgba(244,63,94,0.5); padding:6px 12px; border-radius:8px; font-weight:700; font-size:13px; }}
  table {{ width:100%; border-collapse:collapse; background:#131620; border:1px solid #252b3d; border-radius:12px; overflow:hidden; font-size:13px; }}
  th {{ text-align:left; padding:11px 10px; background:#181c29; color:#939db8; border-bottom:1px solid #252b3d; }}
  td {{ padding:10px; border-bottom:1px solid rgba(37,43,61,0.55); vertical-align:top; }}
  .bad-row {{ background:rgba(244,63,94,0.08); }}
  .err {{ margin-top:6px; color:#fda4af; font-size:12px; font-weight:600; }}
  .pill {{ display:inline-block; padding:2px 7px; border-radius:6px; background:#1e293b; color:#93c5fd; font-size:11px; font-weight:700; margin:0 4px 4px 0; }}
  .muted {{ color:#64748b; }}
</style></head>
<body><div class="wrap">
  <div class="head">
    <div>
      <h1 style="margin:0 0 4px;font-size:22px;">Loop Ledger Audit — {html.escape(str(ledger.get('title', 'Untitled Script')))}</h1>
      <div style="color:#939db8;font-size:13px;">Score: {report['score']}/100 · {report['total_lines']} lines · Spine closes at line {report.get('spine_closed_line') or '—'}</div>
    </div>
    {status_badge}
  </div>
  <table>
    <thead><tr><th>#</th><th>Spoken Line</th><th>Tells</th><th>Closes</th><th>Opens</th><th>Viewer's Question</th><th>Active Loops</th></tr></thead>
    <tbody>{"".join(rows_html)}</tbody>
  </table>
</div></body></html>"""
    out_path.write_text(doc, encoding="utf-8")
    return out_path
