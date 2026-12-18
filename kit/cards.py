"""Swipeable 1080x1620 mobile carousel cards + portable delivery (local/iMessage/Slack/Telegram)."""
from __future__ import annotations

import base64
import datetime as dt
import html
import json
import re
import subprocess
from pathlib import Path
from typing import Any

import yaml
from PIL import Image
from playwright.sync_api import sync_playwright

from kit import config, llm, notify, teardown

CARDS_ROOT = config.DATA_DIR / "cards"


def _extract_post_id(url: str) -> str:
    raw = url or ""
    m = re.search(r"/video/(\d+)", raw)
    if m:
        return m.group(1)
    m = re.search(r"/(?:reel|p)/([A-Za-z0-9_-]+)", raw)
    return m.group(1) if m else ""


def _clean_sentence_cap(text: str, max_chars: int) -> str:
    t = " ".join((text or "").split()).strip()
    if len(t) <= max_chars:
        return t
    sents = re.split(r"(?<=[.!?])\s+", t)
    acc = ""
    for s in sents:
        cand = f"{acc} {s}".strip() if acc else s
        if len(cand) <= max_chars:
            acc = cand
        else:
            break
    if acc:
        return acc
    cut = t[:max_chars].rsplit(" ", 1)[0].rstrip(",;:-—")
    return cut or t[:max_chars]


def _condense_daily_cards(cards: list[dict[str, Any]]) -> dict[int, dict[str, Any]]:
    if not cards:
        return {}
    payload = [
        {
            "rank": int(c["rank"]),
            "style": c.get("style", "A"),
            "artifact_ref": c.get("artifact_ref", ""),
            "on_screen_hook": c.get("on_screen_hook", ""),
            "spoken_opener": c.get("spoken_opener", ""),
            "beats": c.get("beats", []),
            "proof_to_grab": c.get("proof_to_grab", ""),
            "shooting_note": c.get("shooting_note", ""),
        }
        for c in cards
    ]
    prompt = (
        "Output ONLY a raw RFC-8259 JSON array starting with '[' and ending with ']'. No markdown fences.\n\n"
        f"Condense each prompt card for {config.COHORT_LABEL} so it fits cleanly on a 1080x1620 mobile swipe card with ZERO truncated sentences:\n"
        "- rank (integer, keep exact)\n"
        "- opener (punchy complete spoken opener <= 16 words)\n"
        "- pill (<= 8 words, empty string if Style B)\n"
        "- beats (array of EXACTLY 4 crisp complete bullets, each <= 8 words)\n"
        "- grab (crisp complete phrase <= 9 words)\n"
        "- shoot (crisp complete phrase <= 9 words)\n"
        "Preserve natural conversational voice and all real numbers.\n\n"
        f"Cards:\n{json.dumps(payload)}"
    )
    try:
        out, _ = llm.run_prompt(prompt, timeout=90)
        m = re.search(r"\[\s*\{.*\}\s*\]", out, re.S)
        if m:
            rows = json.loads(m.group(0))
            return {int(r["rank"]): r for r in rows if "rank" in r}
    except Exception as exc:
        print(f"  [cards: daily condense fallback] {exc}", flush=True)
    return {}


def _find_or_download_mp4(post_id: str, url: str, handle: str) -> Path | None:
    if not post_id:
        return None
    for p in config.CLIPS_DIR.glob(f"*_{post_id}.mp4"):
        if p.exists() and p.stat().st_size > 20_000:
            return p
    target = config.CLIPS_DIR / f"card_{handle.lstrip('@')}_{post_id}.mp4"
    try:
        teardown.download_clip({"post_id": post_id, "url": url}, target)
        return target
    except Exception as exc:
        print(f"  [cards: download skipped] {handle} {post_id}: {str(exc)[:80]}", flush=True)
        return None


def _extract_first5s_keyframes(mp4: Path | None, cache_dir: Path, key: str) -> list[tuple[str, str]]:
    cache_dir.mkdir(parents=True, exist_ok=True)
    if not mp4 or not mp4.exists():
        return []
    try:
        meta = teardown.probe_video(mp4)
        dur = max(float(meta.get("duration_s") or 6.0), 1.5)
    except Exception:
        dur = 6.0

    raw_ts = [0.2, min(2.5, dur * 0.45), min(5.0, dur - 0.25)]
    labels = ["0.0s", "2.5s", "5.0s"]
    out: list[tuple[str, str]] = []
    for i, ts in enumerate(raw_ts):
        ts_c = max(0.05, min(ts, max(dur - 0.15, 0.1)))
        jpg = cache_dir / f"{key}_v2_{i}.jpg"
        if not jpg.exists() or jpg.stat().st_size < 2000:
            subprocess.run(
                [
                    "ffmpeg", "-y", "-v", "error",
                    "-ss", f"{ts_c:.2f}", "-i", str(mp4),
                    "-frames:v", "1",
                    "-vf", "scale=624:720:force_original_aspect_ratio=increase,crop=624:720:(iw-624)/2:(ih-720)*0.20,setsar=1",
                    "-q:v", "2", str(jpg),
                ],
                check=True,
                timeout=30,
            )
        b64 = base64.b64encode(jpg.read_bytes()).decode()
        out.append((labels[i], f"data:image/jpeg;base64,{b64}"))
    return out


def _base_css() -> str:
    acc = config.ACCENT_COLOR
    return f"""
    * {{ box-sizing: border-box; margin: 0; padding: 0; }}
    html, body {{
      width: 1080px;
      height: 1620px;
      overflow: hidden;
      background: #FFFFFF;
      color: #0D0D0D;
      font-family: -apple-system, BlinkMacSystemFont, "Helvetica Neue", Arial, sans-serif;
      font-variant-numeric: tabular-nums;
      -webkit-font-smoothing: antialiased;
    }}
    .bar {{ height: 8px; width: 100%; background: {acc}; }}
    .page {{
      width: 1080px;
      height: 1612px;
      padding: 48px 56px;
      display: flex;
      flex-direction: column;
      justify-content: space-between;
    }}
    .top {{
      display: flex;
      justify-content: space-between;
      align-items: center;
      gap: 12px;
      padding-bottom: 16px;
      border-bottom: 2px solid #E5E5E5;
    }}
    .meta {{
      font-size: 30px;
      font-weight: 700;
      color: #0D0D0D;
      white-space: nowrap;
      overflow: hidden;
      text-overflow: ellipsis;
      min-width: 0;
    }}
    .accent {{ color: {acc}; }}
    .pill {{
      font-size: 30px;
      font-weight: 700;
      padding: 6px 14px;
      border-radius: 8px;
      background: #F5F5F5;
      color: #0D0D0D;
      border: 2px solid #0D0D0D;
      white-space: nowrap;
      flex-shrink: 0;
    }}
    .strip-wrap {{ display: flex; flex-direction: column; gap: 16px; }}
    .strip-head {{ display: flex; justify-content: space-between; align-items: center; }}
    .label {{ font-size: 30px; font-weight: 700; color: #525252; letter-spacing: 0.04em; text-transform: uppercase; }}
    .strip {{ display: flex; gap: 16px; width: 968px; }}
    .kf {{ width: 312px; display: flex; flex-direction: column; gap: 8px; }}
    .kf img {{ width: 312px; height: 360px; object-fit: cover; border-radius: 12px; background: #F5F5F5; display: block; }}
    .kf-empty {{ width: 312px; height: 360px; border-radius: 12px; background: #F5F5F5; }}
    .kf span {{ font-size: 30px; font-weight: 400; color: #525252; }}
    .display {{ font-size: 50px; font-weight: 700; line-height: 1.16; letter-spacing: -0.015em; color: #0D0D0D; }}
    .slot {{ display: inline-block; background: #F5F5F5; color: {acc}; padding: 4px 12px; border-radius: 8px; }}
    .well {{ background: #F5F5F5; border-radius: 16px; padding: 24px 32px; display: flex; flex-direction: column; gap: 12px; }}
    .body-text {{ font-size: 34px; font-weight: 400; line-height: 1.32; color: #0D0D0D; }}
    .body-sec {{ font-size: 34px; font-weight: 400; line-height: 1.32; color: #525252; }}
    .foot {{ padding-top: 16px; border-top: 2px solid #E5E5E5; font-size: 30px; line-height: 1.32; color: #525252; display: flex; flex-direction: column; gap: 8px; }}
    .foot strong {{ font-weight: 700; color: #0D0D0D; }}
    """


def _filmstrip_html(frames: list[tuple[str, str]], right_label: str) -> str:
    tiles = []
    for lbl, uri in frames:
        tiles.append(f'<div class="kf"><img src="{uri}" alt="{html.escape(lbl)}"><span>{html.escape(lbl)}</span></div>')
    while len(tiles) < 3:
        lbl = ("0.0s", "2.5s", "5.0s")[len(tiles)]
        tiles.append(f'<div class="kf"><div class="kf-empty"></div><span>{lbl}</span></div>')
    return f"""
    <div class="strip-wrap">
      <div class="strip-head">
        <span class="label">First 5s</span>
        <span class="label">{html.escape(right_label)}</span>
      </div>
      <div class="strip">{"".join(tiles)}</div>
    </div>
    """


def _render_daily_html(card: dict[str, Any], compact: dict[str, Any] | None, total: int, ex_handle: str, frames: list[tuple[str, str]]) -> str:
    idx = int(card["rank"])
    style = card.get("style", "A")
    art = _clean_sentence_cap(card.get("artifact_ref", ""), 28)
    opener = (compact or {}).get("opener") or _clean_sentence_cap(card.get("spoken_opener", ""), 95)
    orig_pill = (card.get("on_screen_hook") or "").strip()
    pill_txt = "" if (style == "B" or not orig_pill) else ((compact or {}).get("pill") or orig_pill).strip()
    beats = (compact or {}).get("beats") or [_clean_sentence_cap(str(b), 52) for b in (card.get("beats") or [])[:4]]
    grab = (compact or {}).get("grab") or _clean_sentence_cap(card.get("proof_to_grab", ""), 56)
    shoot = (compact or {}).get("shoot") or _clean_sentence_cap(card.get("shooting_note", ""), 56)

    pill_block = (
        f'<div class="body-sec"><strong class="accent">PILL:</strong> “{html.escape(pill_txt)}”</div>'
        if pill_txt
        else '<div class="body-sec"><strong class="accent">FRAME 0:</strong> Raw selfie open, no top pill.</div>'
    )
    beats_html = "".join(f'<div class="body-text">{i + 1}. {html.escape(str(b))}</div>' for i, b in enumerate(beats[:4]))
    ref_lbl = f"Model: {ex_handle}" if ex_handle else "Reference"

    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><style>{_base_css()}</style></head>
<body>
  <div class="bar"></div>
  <div class="page">
    <div class="top">
      <div class="meta"><span class="accent">{idx:02d}/{total:02d}</span> · {html.escape(art)}</div>
      <div class="pill">STYLE {html.escape(style)}</div>
    </div>
    {_filmstrip_html(frames, ref_lbl)}
    <div class="display">“{html.escape(opener)}”</div>
    <div class="well">{pill_block}{beats_html}</div>
    <div class="foot">
      <div><strong>GRAB:</strong> {html.escape(grab)}</div>
      <div><strong>SHOOT:</strong> {html.escape(shoot)}</div>
    </div>
  </div>
</body></html>"""


def _extract_next_beat(spoken_hook: str, transcript_head: str) -> str:
    head_words = (transcript_head or "").split()
    hook_words = (spoken_hook or "").split()
    if len(head_words) <= len(hook_words) + 4:
        return ""
    start = len(hook_words)
    if start < len(head_words) and hook_words:
        tail_clean = re.sub(r"\W+", "", hook_words[-1]).lower()
        cand_clean = re.sub(r"\W+", "", head_words[start]).lower()
        if tail_clean and tail_clean == cand_clean:
            start += 1
    rem = " ".join(head_words[start:]).lstrip(" ,.;:-—")
    if len(rem) < 18:
        return ""
    return rem[0].upper() + rem[1:]


def _render_breakout_html(item: dict[str, Any], total: int, frames: list[tuple[str, str]]) -> str:
    idx = int(item["rank"])
    handle = "@" + item["handle"].lstrip("@")
    mult = int(round(float(item["x_median"])))
    intent = float(item.get("intent_pct") or 0.0)
    style = item.get("recommended_style", "A")
    cat = item.get("hook_category", "Hook Format")

    tmpl_raw = _clean_sentence_cap(item.get("template", ""), 180)
    tmpl_html = re.sub(
        r"\{([^}]+)\}",
        lambda m: f'<span class="slot">{{{html.escape(m.group(1))}}}</span>',
        html.escape(tmpl_raw),
    )
    spoken = _clean_sentence_cap(item.get("spoken_hook", ""), 215)
    next_beat = _extract_next_beat(item.get("spoken_hook", ""), item.get("transcript_head", ""))
    if next_beat:
        foot_html = f'<div><strong>NEXT BEAT:</strong> “{html.escape(_clean_sentence_cap(next_beat, 165))}”</div>'
    else:
        views_i = int(item.get("views") or 0)
        dur_s = int(round(float(item.get("duration_s") or 0)))
        wc = int(item.get("word_count") or 0)
        foot_html = f'<div><strong>CLIP:</strong> {views_i:,} views · {dur_s}s runtime · {wc} words</div>'

    z_str = f" · {float(item['z_score']):.1f}σ" if item.get("z_score") is not None else ""
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><style>{_base_css()}</style></head>
<body>
  <div class="bar"></div>
  <div class="page">
    <div class="top">
      <div class="meta"><span class="accent">{idx:02d}/{total:02d}</span> · {html.escape(handle)} · {mult:,}×{html.escape(z_str)} · {intent:.1f}% S+S</div>
      <div class="pill">STYLE {html.escape(style)}</div>
    </div>
    {_filmstrip_html(frames, cat)}
    <div class="display">{tmpl_html}</div>
    <div class="well">
      <div class="label accent">Original Hook · {item.get('wpm', 0)} WPM</div>
      <div class="body-text">“{html.escape(spoken)}”</div>
    </div>
    <div class="foot">{foot_html}</div>
  </div>
</body></html>"""


def _make_contact_sheet(images: list[Path], out_jpg: Path, cols: int = 5) -> None:
    if not images:
        return
    tw, th = 324, 486
    gap = 16
    rows = (len(images) + cols - 1) // cols
    w = cols * tw + (cols + 1) * gap
    h = rows * th + (rows + 1) * gap
    sheet = Image.new("RGB", (w, h), (15, 16, 20))
    for i, p in enumerate(images):
        r, c = divmod(i, cols)
        im = Image.open(p).convert("RGB").resize((tw, th), Image.Resampling.LANCZOS)
        sheet.paste(im, (gap + c * (tw + gap), gap + r * (th + gap)))
    out_jpg.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out_jpg, quality=90)


def _render_html_to_jpg(items: list[tuple[Path, str, Path]]) -> None:
    if not items:
        return
    with sync_playwright() as p:
        try:
            b = p.chromium.launch(channel="chrome", headless=True)
        except Exception:
            b = p.chromium.launch(headless=True)
        pg = b.new_page(viewport={"width": 1080, "height": 1620}, device_scale_factor=1)
        for html_path, html_doc, jpg_path in items:
            html_path.parent.mkdir(parents=True, exist_ok=True)
            jpg_path.parent.mkdir(parents=True, exist_ok=True)
            html_path.write_text(html_doc)
            pg.set_content(html_doc, wait_until="load")
            pg.screenshot(path=str(jpg_path), type="jpeg", quality=92)
        b.close()


def _sent_breakouts_path() -> Path:
    return config.DATA_DIR / "state" / "sent_breakouts.json"


def _load_sent_breakouts() -> dict[str, list[str]]:
    p = _sent_breakouts_path()
    if p.exists():
        try:
            d = json.loads(p.read_text())
            if isinstance(d, dict):
                return {str(k): [str(x) for x in v] for k, v in d.items() if isinstance(v, list)}
        except Exception:
            pass
    return {}


def _save_sent_breakouts(data: dict[str, list[str]]) -> None:
    p = _sent_breakouts_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({k: v[-100:] for k, v in data.items()}, indent=2))


def _select_breakouts_to_send(pairs: list[tuple[Path, dict[str, Any]]], recipient_key: str, max_breakouts: int) -> list[tuple[Path, dict[str, Any]]]:
    if max_breakouts <= 0 or len(pairs) <= max_breakouts:
        return list(pairs)
    hist = _load_sent_breakouts()
    seen = set(hist.get(recipient_key, []))
    unseen = [pr for pr in pairs if str(pr[1].get("post_id", "")) not in seen]
    if len(unseen) >= max_breakouts:
        return unseen[:max_breakouts]
    picked_ids = {str(pr[1].get("post_id", "")) for pr in unseen}
    topup = [pr for pr in pairs if str(pr[1].get("post_id", "")) not in picked_ids]
    return (unseen + topup)[:max_breakouts]


def run_cards(
    con,
    *,
    deck: str = "all",
    date_str: str = "",
    sample_only: bool = False,
    reuse_existing: bool = False,
    max_breakouts: int | None = None,
    send: bool = False,
    delivery_mode: str = "",
    to: str = "",
) -> dict[str, Any]:
    today = date_str or dt.date.today().isoformat()
    out_root = CARDS_ROOT / today
    kf_dir = out_root / "_keyframes"
    html_dir = out_root / "_html"
    max_bk = int(max_breakouts if max_breakouts is not None else (config.CARDS_CFG.get("max_breakouts") or 5))

    lib_yaml = config.DATA_DIR / "library" / "formats_library.yaml"
    fmt_map: dict[str, dict[str, Any]] = {}
    if lib_yaml.exists():
        lib_data = yaml.safe_load(lib_yaml.read_text()) or {}
        for f in lib_data.get("formats", []):
            fmt_map[f["slug"]] = f

    render_queue: list[tuple[Path, str, Path]] = []
    daily_jpgs: list[Path] = []
    breakout_jpgs: list[Path] = []
    daily_meta: list[dict[str, Any]] = []
    breakout_meta: list[dict[str, Any]] = []

    if deck in ("daily", "all"):
        rows = con.execute(
            "SELECT rank, outline_json FROM daily_prompts WHERE prompt_date=? ORDER BY rank",
            (today,),
        ).fetchall()
        cards = [json.loads(r["outline_json"]) for r in rows]
        if sample_only:
            cards = cards[:1]

        need_condense = [
            c for c in cards
            if not (reuse_existing and (out_root / "daily" / f"{int(c['rank']):02d}.jpg").exists())
        ]
        compact_by_rank = _condense_daily_cards(need_condense)

        d_dir = out_root / "daily"
        for c in cards:
            idx = int(c["rank"])
            jpg = d_dir / f"{idx:02d}.jpg"
            hfile = html_dir / f"daily_{idx:02d}.html"
            fspec = fmt_map.get(c.get("format_slug", ""), {})
            exs = fspec.get("exemplars") or []
            ex = exs[0] if exs else {}
            ex_url = ex.get("url", "")
            ex_handle = ex.get("handle", "")
            ex_pid = _extract_post_id(ex_url)
            daily_meta.append({"card": c, "ex_handle": ex_handle, "ex_url": ex_url})

            if not (reuse_existing and jpg.exists() and hfile.exists()):
                mp4 = _find_or_download_mp4(ex_pid, ex_url, ex_handle or "exemplar")
                frames = _extract_first5s_keyframes(mp4, kf_dir, f"daily_{idx:02d}_{ex_pid or 'none'}")
                doc = _render_daily_html(c, compact_by_rank.get(idx), len(rows), ex_handle, frames)
                render_queue.append((hfile, doc, jpg))
            daily_jpgs.append(jpg)

    if deck in ("breakouts", "all"):
        wk_json = config.DATA_DIR / "weekly" / today / "weekly_breakouts.json"
        if not wk_json.exists():
            raise FileNotFoundError(f"Missing {wk_json}; run `./bin/ckit weekly` first.")
        wk_items = (json.loads(wk_json.read_text()) or {}).get("items", [])
        total_wk = len(wk_items)
        if sample_only:
            wk_items = wk_items[:1]

        b_dir = out_root / "breakouts"
        for it in wk_items:
            idx = int(it["rank"])
            jpg = b_dir / f"{idx:02d}.jpg"
            hfile = html_dir / f"breakout_{idx:02d}.html"
            breakout_meta.append(it)

            if not (reuse_existing and jpg.exists() and hfile.exists()):
                mp4 = _find_or_download_mp4(str(it["post_id"]), it["url"], it["handle"])
                frames = _extract_first5s_keyframes(mp4, kf_dir, f"wk_{idx:02d}_{it['post_id']}")
                doc = _render_breakout_html(it, total_wk, frames)
                render_queue.append((hfile, doc, jpg))
            breakout_jpgs.append(jpg)

    _render_html_to_jpg(render_queue)

    qa_daily = out_root / "qa_daily.jpg"
    qa_breakouts = out_root / "qa_breakouts.jpg"
    if not sample_only:
        if daily_jpgs:
            _make_contact_sheet(daily_jpgs, qa_daily, cols=5)
        if breakout_jpgs:
            _make_contact_sheet(breakout_jpgs, qa_breakouts, cols=5)

    delivery_report: dict[str, Any] = {"sent": False}
    if send:
        prefix = f"[{config.COHORT_LABEL}] "
        msgs: list[str] = []
        imgs: list[Path] = []
        if daily_jpgs:
            msgs.append(f"{prefix}{config.CARDS_CFG.get('daily_title', 'Daily Prompts')} ({today}) — {len(daily_jpgs)} cards")
            imgs.extend(daily_jpgs)
            link_lines = [f"{prefix}Daily {len(daily_jpgs)} — Reference Clips & Cut Commands ({today}):"]
            for m in daily_meta:
                c = m["card"]
                ex_str = f" | Ref {m['ex_handle']}: {m['ex_url']}" if m["ex_url"] else ""
                cmd_hook = c.get("on_screen_hook") or ""
                link_lines.append(f"{c['rank']}. [{c['style']}] {c['artifact_ref']}{ex_str}\n   ./bin/ckit cut --aroll <raw.MP4> --style {c['style']} --hook \"{cmd_hook}\"")
            msgs.append("\n".join(link_lines))

        sel_pairs: list[tuple[Path, dict[str, Any]]] = []
        if breakout_jpgs:
            recip_key = to or str(config.DELIVERY_CFG.get("imessage_to") or "default")
            sel_pairs = _select_breakouts_to_send(list(zip(breakout_jpgs, breakout_meta)), recip_key, max_bk)
            msgs.append(f"{prefix}{len(sel_pairs)} of {len(breakout_jpgs)} {config.CARDS_CFG.get('breakout_title', 'Breakouts')} ({today})")
            imgs.extend(p for p, _ in sel_pairs)
            bk_lines = [f"{prefix}Watch Links ({len(sel_pairs)} · {today}):"]
            for _jpg, it in sel_pairs:
                z_lbl = f", {it['z_score']:.1f}σ" if it.get("z_score") is not None else ""
                bk_lines.append(f"{it['rank']}. @{it['handle']} ({int(round(it['x_median']))}x{z_lbl}, {it['hook_category']}) — {it['url']}")
            msgs.append("\n".join(bk_lines))

        delivery_report = notify.deliver_batch(mode=delivery_mode or None, to=to, messages=msgs, images=imgs)
        if delivery_report.get("sent") and sel_pairs:
            recip_key = to or str(config.DELIVERY_CFG.get("imessage_to") or "default")
            hist = _load_sent_breakouts()
            hist.setdefault(recip_key, []).extend(str(it.get("post_id", "")) for _, it in sel_pairs if it.get("post_id"))
            _save_sent_breakouts(hist)

    return {
        "date": today,
        "deck": deck,
        "daily_cards": len(daily_jpgs),
        "breakout_cards": len(breakout_jpgs),
        "qa_daily": str(qa_daily) if qa_daily.exists() else "",
        "qa_breakouts": str(qa_breakouts) if qa_breakouts.exists() else "",
        "html_dir": str(html_dir),
        "delivery": delivery_report,
    }
