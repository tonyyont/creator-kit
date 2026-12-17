"""Glass-Box Pipeline Visualizer: Creators -> Videos Scanned -> 2-sigma Outliers -> Formats -> Daily Cards."""
from __future__ import annotations

import datetime as dt
import html
import json
import sqlite3
import statistics
from pathlib import Path
from typing import Any

import yaml

from kit import config, store


def _safe_json_load(path: Path) -> Any:
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text())
    except Exception:
        return None


def _find_latest_weekly(data_dir: Path, date_str: str = "") -> dict[str, Any] | None:
    weekly_dir = data_dir / "weekly"
    if not weekly_dir.exists():
        return None
    if date_str:
        cand = weekly_dir / date_str / "weekly_breakouts.json"
        if cand.exists():
            return _safe_json_load(cand)
    dirs = sorted([d for d in weekly_dir.iterdir() if d.is_dir() and (d / "weekly_breakouts.json").exists()], reverse=True)
    if dirs:
        return _safe_json_load(dirs[0] / "weekly_breakouts.json")
    return None


def collect_pipeline_data(con: sqlite3.Connection, data_dir: Path, date_str: str = "") -> dict[str, Any]:
    """Assemble full 5-stage provenance JSON from studio.db + library YAML + weekly JSON."""
    creators_raw = [
        dict(r)
        for r in con.execute(
            "SELECT platform, handle, display_name, followers, category_tag, status FROM creators WHERE platform='tiktok' ORDER BY COALESCE(followers, 0) DESC"
        ).fetchall()
    ]

    posts_raw = [
        dict(r)
        for r in con.execute(
            "SELECT post_id, handle, url, created_ts, format, views, likes, comments, shares, saves, caption FROM posts WHERE platform='tiktok' AND format IN ('video', 'reel') AND views IS NOT NULL AND views > 0 ORDER BY COALESCE(created_ts, 0) DESC"
        ).fetchall()
    ]

    pairs_raw = [
        dict(r)
        for r in con.execute(
            """
            SELECT op.pair_id, op.handle, op.outlier_post_id, op.control_post_id,
                   op.z_score, op.local_z, op.x_median, op.intent_rate, op.created_ts,
                   po.views AS out_views, po.url AS out_url, po.caption AS out_caption,
                   po.likes AS out_likes, po.saves AS out_saves, po.shares AS out_shares,
                   pc.views AS ctrl_views, pc.url AS ctrl_url, pc.caption AS ctrl_caption
            FROM outlier_pairs op
            LEFT JOIN posts po ON po.platform=op.platform AND po.post_id=op.outlier_post_id
            LEFT JOIN posts pc ON pc.platform=op.platform AND pc.post_id=op.control_post_id
            WHERE op.platform='tiktok'
            ORDER BY COALESCE(op.z_score, 0) DESC, COALESCE(op.x_median, 0) DESC
            """
        ).fetchall()
    ]

    labels_by_pid: dict[str, dict[str, Any]] = {}
    for r in con.execute("SELECT post_id, labels_json FROM blind_labels WHERE platform='tiktok'").fetchall():
        try:
            labels_by_pid[r["post_id"]] = json.loads(r["labels_json"])
        except Exception:
            pass

    # Group posts by creator for baseline stats & scatter plot
    posts_by_creator: dict[str, list[dict[str, Any]]] = {}
    for p in posts_raw:
        posts_by_creator.setdefault(p["handle"], []).append(p)

    outlier_pids = {p["outlier_post_id"] for p in pairs_raw}
    outlier_count_by_creator: dict[str, int] = {}
    for p in pairs_raw:
        outlier_count_by_creator[p["handle"]] = outlier_count_by_creator.get(p["handle"], 0) + 1

    creators_out: list[dict[str, Any]] = []
    med_by_creator: dict[str, int] = {}
    for c in creators_raw:
        h = c["handle"]
        vids = posts_by_creator.get(h, [])
        views_list = [int(v["views"]) for v in vids if v.get("views")]
        med = int(round(statistics.median(views_list))) if views_list else 0
        best = max(views_list) if views_list else 0
        med_by_creator[h] = med
        creators_out.append({
            "handle": h,
            "display_name": c.get("display_name") or h,
            "followers": int(c.get("followers") or 0),
            "category_tag": c.get("category_tag") or "general",
            "status": c.get("status") or "active",
            "videos_scanned": len(vids),
            "median_views": med,
            "best_views": best,
            "best_x": round(best / max(med, 1), 1) if med else 0.0,
            "outlier_count": outlier_count_by_creator.get(h, 0),
        })

    # Keep up to 35 recent videos + all outliers per creator for crisp SVG rendering across all tracked creators
    videos_out: list[dict[str, Any]] = []
    for c in creators_out:
        h = c["handle"]
        med = max(med_by_creator.get(h, 1), 1)
        vids = posts_by_creator.get(h, [])
        picked_ids: set[str] = set()
        kept: list[dict[str, Any]] = []
        for v in vids:
            if v["post_id"] in outlier_pids or len(kept) < 35:
                if v["post_id"] not in picked_ids:
                    picked_ids.add(v["post_id"])
                    kept.append(v)
        for v in kept:
            views = int(v["views"] or 0)
            kept_row = {
                "post_id": v["post_id"],
                "handle": h,
                "views": views,
                "median_views": med,
                "x_median": round(views / med, 2),
                "is_outlier": v["post_id"] in outlier_pids,
                "created_ts": v.get("created_ts") or 0,
                "url": v.get("url") or "",
                "caption": (v.get("caption") or "")[:120],
            }
            videos_out.append(kept_row)

    pairs_out: list[dict[str, Any]] = []
    for p in pairs_raw:
        lbl = labels_by_pid.get(p["outlier_post_id"], {})
        pairs_out.append({
            "pair_id": p["pair_id"],
            "handle": p["handle"],
            "outlier_post_id": p["outlier_post_id"],
            "control_post_id": p["control_post_id"],
            "z_score": round(float(p["z_score"]), 2) if p["z_score"] is not None else None,
            "x_median": round(float(p["x_median"]), 1) if p["x_median"] is not None else None,
            "intent_pct": round(float(p["intent_rate"]) * 100, 2) if p["intent_rate"] is not None else None,
            "out_views": int(p["out_views"] or 0),
            "ctrl_views": int(p["ctrl_views"] or 0),
            "out_url": p["out_url"] or "",
            "ctrl_url": p["ctrl_url"] or "",
            "spoken_hook": lbl.get("spoken_hook") or (p["out_caption"] or "")[:140],
            "hook_type": lbl.get("hook_type") or "",
            "style": lbl.get("best_style_template") or "",
            "is_blind_labeled": p["outlier_post_id"] in labels_by_pid,
        })

    # Stage 4: Formats & Statistical Lift
    lib_yaml = data_dir / "library" / "formats_library.yaml"
    lib_data = yaml.safe_load(lib_yaml.read_text()) if lib_yaml.exists() else {}
    formats_list = lib_data.get("formats") or []
    top_traits = (lib_data.get("dataset") or {}).get("top_traits") or []

    # Fallback to DB formats table if YAML missing
    if not formats_list:
        for r in con.execute("SELECT format_slug, title, lift_x, p_value, spec_yaml FROM formats").fetchall():
            try:
                spec = yaml.safe_load(r["spec_yaml"]) or {}
            except Exception:
                spec = {}
            formats_list.append(spec or {"slug": r["format_slug"], "title": r["title"], "signal": {"lift_x": r["lift_x"], "p_value": r["p_value"]}})

    fmt_by_slug = {f.get("slug"): f for f in formats_list if f.get("slug")}

    # Stage 5: Daily Cards + Weekly Breakouts with full lineage
    latest_date = date_str
    if not latest_date:
        r = con.execute("SELECT MAX(prompt_date) AS d FROM daily_prompts").fetchone()
        latest_date = (r["d"] if r and r["d"] else "") or dt.date.today().isoformat()

    daily_rows = con.execute(
        "SELECT prompt_date, rank, format_slug, artifact_ref, hook_text, outline_json FROM daily_prompts WHERE prompt_date=? ORDER BY rank",
        (latest_date,),
    ).fetchall()
    daily_cards: list[dict[str, Any]] = []
    for r in daily_rows:
        try:
            obj = json.loads(r["outline_json"])
        except Exception:
            obj = {}
        slug = r["format_slug"] or obj.get("format_slug", "")
        fspec = fmt_by_slug.get(slug, {})
        exs = fspec.get("exemplars") or []
        daily_cards.append({
            "rank": r["rank"],
            "prompt_date": r["prompt_date"],
            "format_slug": slug,
            "format_title": fspec.get("title") or slug,
            "style": obj.get("style", fspec.get("style_template", "A")),
            "artifact_ref": r["artifact_ref"] or obj.get("artifact_ref", ""),
            "on_screen_hook": obj.get("on_screen_hook", ""),
            "spoken_opener": obj.get("spoken_opener", r["hook_text"] or ""),
            "beats": obj.get("beats", []),
            "proof_to_grab": obj.get("proof_to_grab", ""),
            "provenance_exemplars": exs[:2],
        })

    weekly_data = _find_latest_weekly(data_dir, date_str) or {}
    weekly_items = weekly_data.get("items") or []

    active_creators = sum(1 for c in creators_out if c["status"] == "active" or c["videos_scanned"] > 0)
    return {
        "generated_at": dt.datetime.now().strftime("%Y-%m-%d %H:%M"),
        "date": latest_date,
        "summary": {
            "creators_total": len(creators_out),
            "creators_active": active_creators,
            "videos_scanned": len(posts_raw),
            "outliers_sifted": len(pairs_out),
            "blind_labeled": len(labels_by_pid),
            "formats_mined": len(formats_list),
            "daily_cards": len(daily_cards),
            "weekly_breakouts": len(weekly_items),
        },
        "creators": creators_out,
        "videos": videos_out,
        "outlier_pairs": pairs_out,
        "top_traits": top_traits,
        "formats": formats_list,
        "daily_cards": daily_cards,
        "weekly_breakouts": weekly_items,
    }


def render_pipeline_html(data: dict[str, Any], out_path: Path) -> Path:
    """Render self-contained interactive Glass-Box Pipeline Visualizer HTML."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    payload_json = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")

    html_doc = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>Hook Scout — Glass-Box Pipeline Visualizer</title>
<style>
  :root {{
    --bg: #0b0d12;
    --panel: #131620;
    --panel-2: #191d2b;
    --border: #252b3d;
    --text: #f3f5fa;
    --muted: #939db8;
    --accent: #3b82f6;
    --gold: #f59e0b;
    --green: #10b981;
    --rose: #f43f5e;
  }}
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0; padding: 24px 20px 64px;
    background: var(--bg); color: var(--text);
    font-family: -apple-system, BlinkMacSystemFont, "SF Pro Text", "Helvetica Neue", sans-serif;
    line-height: 1.45;
  }}
  .wrap {{ max-width: 1360px; margin: 0 auto; }}
  header {{ display: flex; justify-content: space-between; align-items: flex-end; gap: 16px; flex-wrap: wrap; margin-bottom: 20px; }}
  h1 {{ margin: 0 0 4px; font-size: 24px; letter-spacing: -0.02em; }}
  .sub {{ color: var(--muted); font-size: 13px; }}
  .filter-pill {{
    display: inline-flex; align-items: center; gap: 8px; padding: 6px 12px;
    background: rgba(59,130,246,0.15); border: 1px solid rgba(59,130,246,0.45);
    border-radius: 999px; font-size: 13px; color: #93c5fd;
  }}
  .filter-pill button {{
    background: none; border: 0; color: #fff; cursor: pointer; font-weight: 700; font-size: 14px; padding: 0 2px;
  }}

  /* Stage Funnel Ribbon */
  .funnel {{
    display: grid; grid-template-columns: repeat(5, minmax(0, 1fr)); gap: 10px;
    margin-bottom: 22px;
  }}
  @media (max-width: 960px) {{ .funnel {{ grid-template-columns: repeat(2, 1fr); }} }}
  .stage-btn {{
    text-align: left; cursor: pointer; position: relative;
    background: var(--panel); border: 1px solid var(--border); border-radius: 12px;
    padding: 14px 16px; color: var(--text); transition: border-color 120ms, background 120ms;
  }}
  .stage-btn:hover {{ border-color: #475569; }}
  .stage-btn.active {{ border-color: var(--accent); background: #161d2f; }}
  .stage-step {{ font-size: 11px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.06em; color: var(--muted); }}
  .stage-num {{ font-size: 26px; font-weight: 800; font-variant-numeric: tabular-nums; margin: 4px 0 2px; }}
  .stage-lbl {{ font-size: 12px; color: var(--muted); }}

  /* Panels */
  .section {{ display: none; }}
  .section.active {{ display: block; }}
  .card {{
    background: var(--panel); border: 1px solid var(--border); border-radius: 14px; padding: 18px; margin-bottom: 18px;
  }}
  .card-head {{ display: flex; justify-content: space-between; align-items: center; gap: 12px; flex-wrap: wrap; margin-bottom: 14px; }}
  .card h2 {{ margin: 0; font-size: 17px; }}
  .controls {{ display: flex; gap: 10px; align-items: center; flex-wrap: wrap; }}
  input[type="search"], select {{
    background: var(--panel-2); color: var(--text); border: 1px solid var(--border);
    border-radius: 8px; padding: 7px 11px; font-size: 13px;
  }}

  /* Tables */
  .tbl-wrap {{ overflow-x: auto; max-height: 540px; overflow-y: auto; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 13px; font-variant-numeric: tabular-nums; }}
  th {{ position: sticky; top: 0; background: #161a26; text-align: left; padding: 10px 10px; color: var(--muted); font-weight: 600; border-bottom: 1px solid var(--border); cursor: pointer; }}
  td {{ padding: 9px 10px; border-bottom: 1px solid rgba(37,43,61,0.55); vertical-align: top; }}
  tr.clickable {{ cursor: pointer; }}
  tr.clickable:hover {{ background: rgba(59,130,246,0.08); }}
  tr.selected {{ background: rgba(59,130,246,0.16); }}

  .badge {{ display: inline-block; padding: 2px 8px; border-radius: 6px; font-size: 11px; font-weight: 700; background: var(--panel-2); border: 1px solid var(--border); color: #cbd5e1; }}
  .badge.gold {{ background: rgba(245,158,11,0.15); border-color: rgba(245,158,11,0.4); color: #fcd34d; }}
  .badge.green {{ background: rgba(16,185,129,0.15); border-color: rgba(16,185,129,0.4); color: #6ee7b7; }}
  .badge.blue {{ background: rgba(59,130,246,0.15); border-color: rgba(59,130,246,0.4); color: #93c5fd; }}
  a {{ color: #60a5fa; text-decoration: none; font-weight: 600; }}
  a:hover {{ text-decoration: underline; }}

  /* Scatter SVG */
  .scatter-box {{ background: #0d1017; border: 1px solid var(--border); border-radius: 12px; padding: 12px; margin-bottom: 16px; position: relative; }}
  .tooltip {{
    position: fixed; pointer-events: none; background: #0b0d12; border: 1px solid #475569;
    border-radius: 8px; padding: 8px 10px; font-size: 12px; color: #fff; max-width: 280px;
    box-shadow: 0 10px 24px rgba(0,0,0,0.5); z-index: 99; display: none;
  }}

  /* Format & Cards Grids */
  .grid-2 {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(380px, 1fr)); gap: 16px; }}
  .bp-card, .daily-card {{
    background: var(--panel-2); border: 1px solid var(--border); border-radius: 12px; padding: 16px;
  }}
  .trace-bar {{
    display: flex; align-items: center; gap: 6px; flex-wrap: wrap;
    font-size: 11px; color: var(--muted); background: #0d1017;
    border: 1px solid var(--border); border-radius: 8px; padding: 7px 10px; margin-bottom: 10px;
  }}
  .opener {{ font-size: 16px; font-weight: 700; color: #fff; margin: 6px 0 10px; }}
  .beats {{ margin: 0 0 10px 18px; padding: 0; font-size: 13px; color: #cbd5e1; }}
  .lift-row {{ display: grid; grid-template-columns: 220px 1fr 90px; gap: 10px; align-items: center; margin-bottom: 8px; font-size: 12px; }}
  .lift-bar-bg {{ height: 10px; background: #0d1017; border-radius: 999px; overflow: hidden; }}
  .lift-bar-fg {{ height: 100%; background: linear-gradient(90deg, #3b82f6, #f59e0b); border-radius: 999px; }}
  .empty {{ padding: 28px; text-align: center; color: var(--muted); border: 1px dashed var(--border); border-radius: 10px; }}
</style>
</head>
<body>
<div class="wrap">
  <header>
    <div>
      <h1>Hook Scout — Glass-Box Pipeline Explorer</h1>
      <div class="sub" id="meta-line">Loading dataset...</div>
    </div>
    <div id="active-filter-wrap"></div>
  </header>

  <nav class="funnel" aria-label="Pipeline Stages">
    <button class="stage-btn active" data-stage="1">
      <div class="stage-step">Stage 1 · Sources</div>
      <div class="stage-num" id="kpi-creators">0</div>
      <div class="stage-lbl">Creators drawn from</div>
    </button>
    <button class="stage-btn" data-stage="2">
      <div class="stage-step">Stage 2 · Scan</div>
      <div class="stage-num" id="kpi-videos">0</div>
      <div class="stage-lbl">Videos scanned vs baseline</div>
    </button>
    <button class="stage-btn" data-stage="3">
      <div class="stage-step">Stage 3 · Sift (2σ)</div>
      <div class="stage-num" id="kpi-outliers">0</div>
      <div class="stage-lbl">Outperformers vs 1:1 controls</div>
    </button>
    <button class="stage-btn" data-stage="4">
      <div class="stage-step">Stage 4 · Mine</div>
      <div class="stage-num" id="kpi-formats">0</div>
      <div class="stage-lbl">Format blueprints distilled</div>
    </button>
    <button class="stage-btn" data-stage="5">
      <div class="stage-step">Stage 5 · Cards</div>
      <div class="stage-num" id="kpi-cards">0</div>
      <div class="stage-lbl">Daily + breakout cards</div>
    </button>
  </nav>

  <!-- STAGE 1 -->
  <section class="section active" id="stage-1">
    <div class="card">
      <div class="card-head">
        <h2>Creators Tracked in Cohort (click any row to inspect their videos &amp; outliers)</h2>
        <div class="controls">
          <input type="search" id="creator-search" placeholder="Filter @handle or niche..." />
          <select id="creator-sort">
            <option value="outliers">Sort: Most 2σ Outliers</option>
            <option value="followers">Sort: Followers</option>
            <option value="median">Sort: Median Views</option>
            <option value="best_x">Sort: Best Multiplier</option>
          </select>
        </div>
      </div>
      <div class="tbl-wrap">
        <table>
          <thead>
            <tr>
              <th>Creator</th><th>Archetype</th><th>Followers</th><th>Videos Scanned</th>
              <th>Median Views</th><th>Best Video</th><th>Best ×Median</th><th>2σ Outliers</th>
            </tr>
          </thead>
          <tbody id="creators-tbody"></tbody>
        </table>
      </div>
    </div>
  </section>

  <!-- STAGE 2 -->
  <section class="section" id="stage-2">
    <div class="card">
      <div class="card-head">
        <h2>Videos Scanned vs. Same-Creator Median Baseline (Log Scale)</h2>
        <div class="controls">
          <span class="badge gold">● 2σ Outperformer</span>
          <span class="badge">● Normal / Baseline Post</span>
        </div>
      </div>
      <div class="scatter-box">
        <svg id="scatter-svg" viewBox="0 0 1100 360" width="100%" height="340"></svg>
      </div>
      <div class="tbl-wrap">
        <table>
          <thead>
            <tr><th>Creator</th><th>Views</th><th>Creator Median</th><th>×Median</th><th>Status</th><th>Caption / Post</th></tr>
          </thead>
          <tbody id="videos-tbody"></tbody>
        </table>
      </div>
    </div>
  </section>

  <!-- STAGE 3 -->
  <section class="section" id="stage-3">
    <div class="card">
      <div class="card-head">
        <h2>Outperformers Sifted Out (2σ Outliers Paired 1:1 with Same-Creator Median Controls)</h2>
        <div class="controls">
          <input type="search" id="outlier-search" placeholder="Search hook or @handle..." />
        </div>
      </div>
      <div class="tbl-wrap">
        <table>
          <thead>
            <tr><th>Creator</th><th>Outlier Views</th><th>Control Views</th><th>Multiplier</th><th>z-score</th><th>Saves+Shares</th><th>Hook / Caption</th><th>Links</th></tr>
          </thead>
          <tbody id="outliers-tbody"></tbody>
        </table>
      </div>
    </div>
  </section>

  <!-- STAGE 4 -->
  <section class="section" id="stage-4">
    <div class="card">
      <div class="card-head"><h2>Statistical Trait Lift (Fisher Exact Test on Paired Outliers vs. Controls)</h2></div>
      <div id="traits-wrap"></div>
    </div>
    <div class="grid-2" id="formats-grid"></div>
  </section>

  <!-- STAGE 5 -->
  <section class="section" id="stage-5">
    <div class="card">
      <div class="card-head"><h2>Daily Film-Ready Prompt Cards (With Provenance Lineage)</h2></div>
      <div class="grid-2" id="daily-grid"></div>
    </div>
    <div class="card">
      <div class="card-head"><h2>Weekly Breakout Cards (Whisper-Verified Spoken Hooks)</h2></div>
      <div class="grid-2" id="weekly-grid"></div>
    </div>
  </section>
</div>

<div class="tooltip" id="tip"></div>

<script>
const DATA = {payload_json};
let selectedCreator = null;

const fmtNum = (n) => (n == null ? "—" : Number(n).toLocaleString());
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, c => ({{"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}}[c]));

function init() {{
  const s = DATA.summary || {{}};
  document.getElementById("meta-line").textContent =
    `Generated ${{DATA.generated_at}} · Target date ${{DATA.date}} · ${{s.creators_active}} active creators · ${{s.blind_labeled}} blinded teardowns`;
  document.getElementById("kpi-creators").textContent = fmtNum(s.creators_total);
  document.getElementById("kpi-videos").textContent = fmtNum(s.videos_scanned);
  document.getElementById("kpi-outliers").textContent = fmtNum(s.outliers_sifted);
  document.getElementById("kpi-formats").textContent = fmtNum(s.formats_mined);
  document.getElementById("kpi-cards").textContent = fmtNum((s.daily_cards || 0) + (s.weekly_breakouts || 0));

  document.querySelectorAll(".stage-btn").forEach(btn => {{
    btn.addEventListener("click", () => switchStage(btn.dataset.stage));
  }});
  document.getElementById("creator-search").addEventListener("input", renderCreators);
  document.getElementById("creator-sort").addEventListener("change", renderCreators);
  document.getElementById("outlier-search").addEventListener("input", renderOutliers);

  renderAll();
}}

function switchStage(stageNum) {{
  document.querySelectorAll(".stage-btn").forEach(b => b.classList.toggle("active", b.dataset.stage === String(stageNum)));
  document.querySelectorAll(".section").forEach(sec => sec.classList.toggle("active", sec.id === `stage-${{stageNum}}`));
}}

function setCreatorFilter(handle) {{
  selectedCreator = (selectedCreator === handle) ? null : handle;
  renderFilterBadge();
  renderCreators();
  renderVideos();
  renderOutliers();
}}

function renderFilterBadge() {{
  const wrap = document.getElementById("active-filter-wrap");
  if (!selectedCreator) {{ wrap.innerHTML = ""; return; }}
  wrap.innerHTML = `<span class="filter-pill">Filtered to @${{esc(selectedCreator)}} <button onclick="setCreatorFilter(null)" title="Clear filter">×</button></span>`;
}}

function renderAll() {{
  renderFilterBadge();
  renderCreators();
  renderVideos();
  renderOutliers();
  renderFormats();
  renderCards();
}}

function renderCreators() {{
  const q = (document.getElementById("creator-search").value || "").toLowerCase().trim();
  const sortKey = document.getElementById("creator-sort").value;
  let rows = (DATA.creators || []).filter(c =>
    !q || c.handle.toLowerCase().includes(q) || (c.category_tag || "").toLowerCase().includes(q)
  );
  rows.sort((a, b) => {{
    if (sortKey === "followers") return b.followers - a.followers;
    if (sortKey === "median") return b.median_views - a.median_views;
    if (sortKey === "best_x") return b.best_x - a.best_x;
    return (b.outlier_count - a.outlier_count) || (b.best_x - a.best_x);
  }});

  const tbody = document.getElementById("creators-tbody");
  if (!rows.length) {{
    tbody.innerHTML = `<tr><td colspan="8" class="empty">No creators in DB yet. Run <code>./bin/ckit backfill</code>.</td></tr>`;
    return;
  }}
  tbody.innerHTML = rows.map(c => `
    <tr class="clickable ${{selectedCreator === c.handle ? 'selected' : ''}}" onclick="setCreatorFilter('${{esc(c.handle)}}')">
      <td><strong>@${{esc(c.handle)}}</strong></td>
      <td><span class="badge">${{esc(c.category_tag)}}</span></td>
      <td>${{fmtNum(c.followers)}}</td>
      <td>${{fmtNum(c.videos_scanned)}}</td>
      <td>${{fmtNum(c.median_views)}}</td>
      <td>${{fmtNum(c.best_views)}}</td>
      <td>${{c.best_x}}×</td>
      <td>${{c.outlier_count > 0 ? `<span class="badge gold">${{c.outlier_count}}</span>` : "0"}}</td>
    </tr>
  `).join("");
}}

function renderVideos() {{
  const rows = (DATA.videos || []).filter(v => !selectedCreator || v.handle === selectedCreator);
  const tbody = document.getElementById("videos-tbody");
  if (!rows.length) {{
    tbody.innerHTML = `<tr><td colspan="6" class="empty">No scanned videos available for current filter.</td></tr>`;
  }} else {{
    tbody.innerHTML = rows.slice(0, 200).map(v => `
      <tr>
        <td>@${{esc(v.handle)}}</td>
        <td><strong>${{fmtNum(v.views)}}</strong></td>
        <td>${{fmtNum(v.median_views)}}</td>
        <td>${{v.x_median}}×</td>
        <td>${{v.is_outlier ? '<span class="badge gold">2σ Outlier</span>' : '<span class="badge">Baseline</span>'}}</td>
        <td><a href="${{esc(v.url)}}" target="_blank">${{esc(v.caption || v.post_id)}}</a></td>
      </tr>
    `).join("");
  }}
  renderScatter(rows);
}}

function renderScatter(rows) {{
  const svg = document.getElementById("scatter-svg");
  const W = 1100, H = 340, padL = 70, padR = 24, padT = 22, padB = 40;
  if (!rows.length) {{
    svg.innerHTML = `<text x="550" y="170" fill="#939db8" text-anchor="middle" font-size="14">No video points to plot yet.</text>`;
    return;
  }}
  const xs = rows.map(r => Math.log10(Math.max(r.median_views, 100)));
  const ys = rows.map(r => Math.log10(Math.max(r.views, 100)));
  const minX = Math.floor(Math.min(...xs)), maxX = Math.ceil(Math.max(...xs, minX + 1));
  const minY = Math.floor(Math.min(...ys)), maxY = Math.ceil(Math.max(...ys, minY + 1));
  const sx = (lx) => padL + ((lx - minX) / Math.max(maxX - minX, 0.5)) * (W - padL - padR);
  const sy = (ly) => H - padB - ((ly - minY) / Math.max(maxY - minY, 0.5)) * (H - padT - padB);

  let out = "";
  for (let gx = minX; gx <= maxX; gx++) {{
    const x = sx(gx);
    out += `<line x1="${{x}}" y1="${{padT}}" x2="${{x}}" y2="${{H - padB}}" stroke="#1e2433" />`;
    out += `<text x="${{x}}" y="${{H - 16}}" fill="#939db8" font-size="11" text-anchor="middle">10^${{gx}}</text>`;
  }}
  for (let gy = minY; gy <= maxY; gy++) {{
    const y = sy(gy);
    out += `<line x1="${{padL}}" y1="${{y}}" x2="${{W - padR}}" y2="${{y}}" stroke="#1e2433" />`;
    out += `<text x="${{padL - 8}}" y="${{y + 4}}" fill="#939db8" font-size="11" text-anchor="end">10^${{gy}}</text>`;
  }}
  // 1x baseline diagonal
  const dLo = Math.max(minX, minY), dHi = Math.min(maxX, maxY);
  if (dHi > dLo) {{
    out += `<line x1="${{sx(dLo)}}" y1="${{sy(dLo)}}" x2="${{sx(dHi)}}" y2="${{sy(dHi)}}" stroke="#475569" stroke-dasharray="5 5" />`;
  }}
  out += `<text x="${{W/2}}" y="${{H - 3}}" fill="#939db8" font-size="11" text-anchor="middle">Creator Median Views (log10)</text>`;

  // Plot baseline dots first, then outliers on top
  const ordered = [...rows].sort((a, b) => Number(a.is_outlier) - Number(b.is_outlier));
  for (const v of ordered.slice(0, 1200)) {{
    const cx = sx(Math.log10(Math.max(v.median_views, 100)));
    const cy = sy(Math.log10(Math.max(v.views, 100)));
    const col = v.is_outlier ? "#f59e0b" : "#475569";
    const rad = v.is_outlier ? 5 : 3;
    const op = v.is_outlier ? "0.95" : "0.45";
    out += `<circle cx="${{cx.toFixed(1)}}" cy="${{cy.toFixed(1)}}" r="${{rad}}" fill="${{col}}" fill-opacity="${{op}}" data-info="${{esc(`@${{v.handle}} · ${{fmtNum(v.views)}} views (${{v.x_median}}× median)`)}}" />`;
  }}
  svg.innerHTML = out;
  const tip = document.getElementById("tip");
  svg.querySelectorAll("circle").forEach(c => {{
    c.addEventListener("mouseenter", (e) => {{
      tip.textContent = c.dataset.info;
      tip.style.display = "block";
      tip.style.left = (e.clientX + 12) + "px";
      tip.style.top = (e.clientY + 12) + "px";
    }});
    c.addEventListener("mouseleave", () => {{ tip.style.display = "none"; }});
  }});
}}

function renderOutliers() {{
  const q = (document.getElementById("outlier-search").value || "").toLowerCase().trim();
  const rows = (DATA.outlier_pairs || []).filter(p =>
    (!selectedCreator || p.handle === selectedCreator) &&
    (!q || p.handle.toLowerCase().includes(q) || (p.spoken_hook || "").toLowerCase().includes(q))
  );
  const tbody = document.getElementById("outliers-tbody");
  if (!rows.length) {{
    tbody.innerHTML = `<tr><td colspan="8" class="empty">No 2σ outlier pairs match current filter.</td></tr>`;
    return;
  }}
  tbody.innerHTML = rows.map(p => `
    <tr>
      <td><strong>@${{esc(p.handle)}}</strong></td>
      <td><strong>${{fmtNum(p.out_views)}}</strong></td>
      <td>${{fmtNum(p.ctrl_views)}}</td>
      <td><span class="badge gold">${{p.x_median}}×</span></td>
      <td>${{p.z_score != null ? p.z_score + "σ" : "—"}}</td>
      <td>${{p.intent_pct != null ? p.intent_pct + "%" : "—"}}</td>
      <td>${{esc(p.spoken_hook)}} ${{p.style ? `<span class="badge blue">Style ${{esc(p.style)}}</span>` : ""}}</td>
      <td><a href="${{esc(p.out_url)}}" target="_blank">Outlier</a> · <a href="${{esc(p.ctrl_url)}}" target="_blank">Control</a></td>
    </tr>
  `).join("");
}}

function renderFormats() {{
  const traits = DATA.top_traits || [];
  const tw = document.getElementById("traits-wrap");
  if (!traits.length) {{
    tw.innerHTML = `<div class="empty">Run <code>./bin/ckit mine</code> to compute Fisher exact trait lifts.</div>`;
  }} else {{
    tw.innerHTML = traits.slice(0, 10).map(t => {{
      const pct = Math.min(100, Math.round((Number(t.lift_x || 1) / 5.0) * 100));
      return `<div class="lift-row">
        <code>${{esc(t.trait)}}</code>
        <div class="lift-bar-bg"><div class="lift-bar-fg" style="width:${{pct}}%"></div></div>
        <span><strong>${{t.lift_x}}×</strong> (p=${{t.p_value}})</span>
      </div>`;
    }}).join("");
  }}

  const fg = document.getElementById("formats-grid");
  const fmts = DATA.formats || [];
  if (!fmts.length) {{
    fg.innerHTML = `<div class="empty">No format blueprints built yet.</div>`;
    return;
  }}
  fg.innerHTML = fmts.map(f => `
    <div class="bp-card">
      <div class="card-head" style="margin-bottom:8px;">
        <strong>${{esc(f.title)}}</strong>
        <span class="badge blue">Style ${{esc(f.style_template || "A")}}</span>
      </div>
      <div class="sub" style="margin-bottom:8px;">${{esc(f.hook_formula || "")}}</div>
      <ul class="beats">${{(f.beat_spine || []).map(b => `<li>${{esc(b)}}</li>`).join("")}}</ul>
      <div class="sub"><strong>Exemplars:</strong> ${{(f.exemplars || []).map(e => `<a href="${{esc(e.url)}}" target="_blank">${{esc(e.handle)}} (${{e.x_median}}×)</a>`).join(" · ") || "None yet"}}</div>
    </div>
  `).join("");
}}

function renderCards() {{
  const dg = document.getElementById("daily-grid");
  const dc = DATA.daily_cards || [];
  if (!dc.length) {{
    dg.innerHTML = `<div class="empty">No daily cards generated yet. Run <code>./bin/ckit daily</code>.</div>`;
  }} else {{
    dg.innerHTML = dc.map(c => {{
      const exs = (c.provenance_exemplars || []).map(e => `${{esc(e.handle)}} (${{e.x_median}}×)`).join(", ") || "Format baseline";
      return `<div class="daily-card">
        <div class="trace-bar">
          <span class="badge green">Card #${{c.rank}}</span>
          <span>← ${{esc(c.format_title)}}</span>
          <span>← ${{exs}}</span>
        </div>
        <div class="sub">Artifact Seed: <strong>${{esc(c.artifact_ref)}}</strong> · Style ${{esc(c.style)}}</div>
        <div class="opener">“${{esc(c.spoken_opener)}}”</div>
        <ul class="beats">${{(c.beats || []).map(b => `<li>${{esc(b)}}</li>`).join("")}}</ul>
      </div>`;
    }}).join("");
  }}

  const wg = document.getElementById("weekly-grid");
  const wk = DATA.weekly_breakouts || [];
  if (!wk.length) {{
    wg.innerHTML = `<div class="empty">No weekly breakout cards yet. Run <code>./bin/ckit weekly</code>.</div>`;
  }} else {{
    wg.innerHTML = wk.map(w => `
      <div class="daily-card">
        <div class="trace-bar">
          <span class="badge gold">#${{w.rank}} @${{esc(w.handle)}}</span>
          <span>${{fmtNum(w.views)}} views (${{w.x_median}}×)</span>
          <span>${{esc(w.hook_category)}}</span>
        </div>
        <div class="opener">${{esc(w.template)}}</div>
        <div class="sub" style="margin-bottom:6px;"><strong>Spoken Hook:</strong> “${{esc(w.spoken_hook)}}”</div>
        <div class="sub"><strong>Remix:</strong> “${{esc(w.creator_remix || w.tony_remix || "")}}” · <a href="${{esc(w.url)}}" target="_blank">Watch ↗</a></div>
      </div>
    `).join("");
  }}
}}

init();
</script>
</body>
</html>
"""
    out_path.write_text(html_doc, encoding="utf-8")
    return out_path


def run_visualize(
    *,
    db_path: Path | None = None,
    data_dir: Path | None = None,
    out_path: Path | None = None,
    date_str: str = "",
) -> dict[str, Any]:
    d_dir = (data_dir or config.DATA_DIR).expanduser()
    d_path = (db_path or config.DB_PATH).expanduser()
    o_path = (out_path or (d_dir / "pipeline_explorer.html")).expanduser()

    con = store.connect(d_path)
    data = collect_pipeline_data(con, d_dir, date_str=date_str)
    render_pipeline_html(data, o_path)
    return {
        "html_path": str(o_path),
        "summary": data["summary"],
    }
