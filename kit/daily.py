"""Artifact-bound daily 5–10 prompt generator (prompts.md + prompts.html)."""
from __future__ import annotations

import datetime as dt
import html
import json
import re
import time
from typing import Any

import yaml

from kit import artifacts, config, hookset_sync, llm

DAILY_DIR = config.DATA_DIR / "daily"


def _load_library_formats() -> list[dict[str, Any]]:
    yaml_path = config.DATA_DIR / "library/formats_library.yaml"
    if not yaml_path.exists():
        raise FileNotFoundError(f"Format library not found at {yaml_path}. Run `ckit build-library` first.")
    data = yaml.safe_load(yaml_path.read_text()) or {}
    return data.get("formats", [])


def _recent_prompt_history(con, days: int = 5) -> list[str]:
    rows = con.execute(
        "SELECT format_slug, hook_text FROM daily_prompts ORDER BY prompt_date DESC, rank ASC LIMIT ?",
        (days * 10,),
    ).fetchall()
    return [f"{r['format_slug']}: {r['hook_text']}" for r in rows]


def _format_taste_exemplars(profile: dict[str, Any] | None) -> str:
    if not profile:
        return ""
    liked = [
        {
            "category": x.get("hook_category") or "",
            "style": x.get("style") or "",
            "headline": str(x.get("headline") or "")[:140],
        }
        for x in (profile.get("liked_templates") or [])[:6]
        if x.get("headline")
    ]
    killed = [
        {
            "category": x.get("hook_category") or "",
            "reason": x.get("kill_reason") or "",
            "headline": str(x.get("headline") or "")[:140],
        }
        for x in (profile.get("killed_examples") or [])[:6]
        if x.get("headline")
    ]
    if not liked and not killed:
        return ""
    lines = ["\nAudience Taste Signal (from Hookset feedback):"]
    if liked:
        lines.append(f"- Prefer hook energy/patterns like these SAVED/FILMED examples: {json.dumps(liked)}")
    if killed:
        lines.append(f"- Avoid patterns/angles like these KILLED examples: {json.dumps(killed)}")
    return "\n".join(lines) + "\n"


def _generate_via_llm(
    today: str,
    count: int,
    formats: list[dict[str, Any]],
    arts: list[dict[str, str]],
    recent_hooks: list[str],
    taste_profile: dict[str, Any] | None = None,
) -> tuple[list[dict[str, Any]], str]:
    fmt_summary = [
        {
            "slug": f["slug"],
            "title": f["title"],
            "style": f["style_template"],
            "hook_formula": f["hook_formula"],
            "beat_spine": f["beat_spine"],
            "preshoot_card": f["preshoot_card"],
        }
        for f in formats
    ]
    voice_str = "; ".join(config.VOICE_RULES) or "Conversational, concrete, zero hype."
    banned_str = ", ".join(config.BANNED_WORDS) or "none"
    taste_block = _format_taste_exemplars(taste_profile)

    prompt = (
        "Output ONLY a raw RFC-8259 JSON array starting with '[' and ending with ']'. No markdown fences.\n"
        f"Today is {today}. You are {config.CREATOR_NAME}'s creative director for {config.COHORT_LABEL}.\n"
        f"Target audience: {config.CREATOR_AUDIENCE}.\n"
        f"Voice rules: {voice_str}\n"
        f"Banned words/cliches (never use): {banned_str}\n\n"
        f"Task: Generate EXACTLY {count} film-today prompt cards by colliding DIFFERENT format blueprints below with concrete seeds from the local artifacts.\n"
        "Ground each prompt in a real observation, number, experiment, or project detail from the artifacts. Avoid repeating recent hooks.\n\n"
        f"Recent hooks to avoid repeating:\n{json.dumps(recent_hooks[:12])}\n\n"
        f"Validated Format Blueprints:\n{json.dumps(fmt_summary)}\n\n"
        f"Local Real Artifacts:\n{json.dumps(arts)}\n"
        f"{taste_block}\n"
        f"Return ONLY a JSON array of {count} objects with exact keys:\n"
        f"- rank (1..{count})\n"
        "- format_slug (must match one of the blueprint slugs)\n"
        "- style (A, B, C, or D matching the format or best fit)\n"
        "- artifact_ref (short relatable topic/artifact title)\n"
        "- on_screen_hook (<= 9 words, crisp native white/black pill headline; empty string if Style B)\n"
        "- spoken_opener (exact 0-4s opening line to say to camera)\n"
        "- beats (array of 4 concise bullet strings, 45-60s total spoken arc)\n"
        "- proof_to_grab (exact 1-2 everyday photos, screenshots, receipts, or B-roll to grab)\n"
        "- shooting_note (1 crisp sentence on framing/setting, e.g., desk 4ft away or outdoor walk)\n"
    )
    out, backend = llm.run_prompt(prompt, timeout=150)
    m = re.search(r"\[\s*\{.*\}\s*\]", out, re.S)
    if not m:
        raise ValueError(f"No JSON array returned by LLM: {out[:240]}")
    cards = json.loads(m.group(0))
    if len(cards) < min(3, count):
        raise ValueError("Too few cards generated")
    return cards[:count], backend


def _deterministic_fallback_cards(count: int, formats: list[dict[str, Any]], arts: list[dict[str, str]]) -> list[dict[str, Any]]:
    cards = []
    for i in range(count):
        f = formats[i % len(formats)]
        a = arts[i % max(len(arts), 1)] if arts else {"title": "Today's experiment", "source": "local", "detail": ""}
        cards.append({
            "rank": i + 1,
            "format_slug": f["slug"],
            "style": f["style_template"],
            "artifact_ref": a["title"],
            "on_screen_hook": "" if f["style_template"] == "B" else f"What I learned testing {a['title']}"[:60],
            "spoken_opener": f"I spent the last 48 hours testing {a['title']} and ran into one detail almost everyone misses.",
            "beats": f["beat_spine"],
            "proof_to_grab": f"Screen recording or photo of {a['title']}",
            "shooting_note": f["preshoot_card"],
        })
    return cards


def generate_daily_prompts(con, *, date_str: str = "", extra_note: str = "", count: int | None = None) -> dict[str, Any]:
    today = date_str or dt.date.today().isoformat()
    n_cards = max(1, min(10, int(count or config.CARDS_CFG.get("daily_count") or 5)))
    formats = _load_library_formats()
    arts = artifacts.harvest_real_artifacts(extra_note=extra_note)
    recent_hooks = _recent_prompt_history(con)
    taste_profile = hookset_sync.fetch_taste_profile()

    try:
        cards, backend = _generate_via_llm(today, n_cards, formats, arts, recent_hooks, taste_profile=taste_profile)
    except Exception as exc:
        print(f"  [daily fallback] {exc}", flush=True)
        backend = "deterministic-fallback"
        cards = _deterministic_fallback_cards(n_cards, formats, arts)

    now = time.time()
    con.execute("DELETE FROM daily_prompts WHERE prompt_date=?", (today,))
    for idx, c in enumerate(cards, 1):
        c["rank"] = idx
        con.execute(
            """
            INSERT OR REPLACE INTO daily_prompts (
                prompt_date, rank, format_slug, artifact_ref, hook_text, outline_json, picked, recorded_ts
            ) VALUES (?, ?, ?, ?, ?, ?, 0, ?)
            """,
            (
                today,
                idx,
                c["format_slug"],
                c.get("artifact_ref", ""),
                c.get("on_screen_hook") or c.get("spoken_opener", ""),
                json.dumps(c),
                now,
            ),
        )
    con.commit()

    out_dir = DAILY_DIR / today
    out_dir.mkdir(parents=True, exist_ok=True)
    md_path = out_dir / "prompts.md"
    html_path = out_dir / "prompts.html"

    md_lines = [
        f"# Daily {len(cards)} Talking-Head Prompts — {today}",
        "",
        f"Generated from **{len(formats)} validated formats** × **{len(arts)} local artifacts** (`{backend}`). Pick one, record ~60s, then run `./bin/ckit cut --aroll <file.MP4> --style <A|B|C|D> --hook \"...\"`.",
        "",
    ]
    cards_html = []
    for c in cards:
        hook_disp = c.get("on_screen_hook") or "(None — raw Frame 0)"
        beats_md = "\n".join(f"  - {b}" for b in c.get("beats", []))
        beats_html = "".join(f"<li>{html.escape(str(b))}</li>" for b in c.get("beats", []))
        md_lines.extend([
            f"## Option {c['rank']} — `{c['format_slug']}` (Style **{c['style']}**)",
            f"- **Local Seed:** `{c.get('artifact_ref', '')}`",
            f"- **On-Screen Hook Pill:** {hook_disp}",
            f"- **Spoken Opener (0–4s):** *\"{c.get('spoken_opener', '')}\"*",
            "- **Beat Spine:**",
            beats_md,
            f"- **Proof to Grab:** {c.get('proof_to_grab', '')}",
            f"- **Shooting Note:** {c.get('shooting_note', '')}",
            f"- **Auto-Cut Command:** `./bin/ckit cut --aroll <raw.MP4> --style {c['style']} --hook \"{c.get('on_screen_hook', '')}\"`",
            "",
        ])
        cards_html.append(f"""
        <article class="card">
          <div class="top">
            <span class="badge">OPTION {c['rank']} · STYLE {html.escape(str(c['style']))}</span>
            <span class="slug">{html.escape(str(c['format_slug']))}</span>
          </div>
          <div class="art">Artifact: <strong>{html.escape(str(c.get('artifact_ref', '')))}</strong></div>
          <div class="hook-box"><span class="lbl">On-Screen Pill:</span> {html.escape(str(hook_disp))}</div>
          <p class="opener">"{html.escape(str(c.get('spoken_opener', '')))}"</p>
          <ul>{beats_html}</ul>
          <div class="meta"><strong>Grab:</strong> {html.escape(str(c.get('proof_to_grab', '')))}</div>
          <div class="meta"><strong>Shoot:</strong> {html.escape(str(c.get('shooting_note', '')))}</div>
          <pre>./bin/ckit cut --aroll &lt;raw.MP4&gt; --style {html.escape(str(c['style']))} --hook "{html.escape(str(c.get('on_screen_hook', '')))}"</pre>
        </article>
        """)

    md_path.write_text("\n".join(md_lines))
    html_path.write_text(f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Daily {len(cards)} Prompts — {html.escape(today)}</title>
<style>
  :root {{ --bg:#0F1014; --card:#171922; --line:#282C3A; --fg:#F4F5F8; --muted:#9EA4B8; --acc:#F4B740; }}
  * {{ box-sizing:border-box; }}
  body {{ margin:0; padding:24px 18px 56px; background:var(--bg); color:var(--fg); font-family:-apple-system,BlinkMacSystemFont,'Helvetica Neue',sans-serif; line-height:1.45; }}
  .wrap {{ max-width:920px; margin:0 auto; }}
  h1 {{ margin:0 0 6px; font-size:24px; }}
  .lead {{ color:var(--muted); margin:0 0 22px; font-size:14px; }}
  .card {{ background:var(--card); border:1px solid var(--line); border-radius:14px; padding:18px; margin-bottom:18px; }}
  .top {{ display:flex; justify-content:space-between; align-items:center; gap:8px; flex-wrap:wrap; margin-bottom:10px; }}
  .badge {{ background:#242938; color:var(--acc); font-family:'SF Mono',Menlo,monospace; font-size:12px; font-weight:700; padding:4px 9px; border-radius:6px; }}
  .slug {{ font-family:'SF Mono',Menlo,monospace; font-size:12px; color:var(--muted); }}
  .art {{ font-size:13px; color:var(--muted); margin-bottom:10px; }}
  .hook-box {{ background:#111319; border:1px solid var(--line); border-radius:8px; padding:10px 12px; font-size:15px; font-weight:700; margin-bottom:10px; }}
  .lbl {{ color:var(--acc); font-weight:600; font-size:12px; text-transform:uppercase; margin-right:6px; }}
  .opener {{ font-style:italic; color:#DCE0EE; margin:0 0 10px; font-size:15px; }}
  ul {{ margin:0 0 12px 18px; padding:0; color:#D0D5E6; font-size:14px; }}
  li {{ margin-bottom:4px; }}
  .meta {{ font-size:13px; color:var(--muted); margin-bottom:4px; }}
  pre {{ background:#0B0C10; border:1px solid var(--line); border-radius:8px; padding:10px; overflow-x:auto; font-size:12px; color:#8DE8B0; margin:10px 0 0; }}
</style></head>
<body><div class="wrap">
  <h1>Today's {len(cards)} Film-Ready Prompts ({html.escape(today)})</h1>
  <p class="lead">Bound to your local notes, objectives, and recent projects. Camera 3.5–4.5ft away at eye level.</p>
  {"".join(cards_html)}
</div></body></html>""")

    return {
        "date": today,
        "backend": backend,
        "cards": len(cards),
        "md_path": str(md_path),
        "html_path": str(html_path),
    }
