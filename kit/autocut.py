"""1-command A-roll -> postable 1080x1920 Reel compiler for Styles A, B, C, and D."""
from __future__ import annotations

import base64
import html
import json
import math
import subprocess
from pathlib import Path
from typing import Any

import mlx_whisper
from PIL import Image, ImageDraw
from playwright.sync_api import sync_playwright

from kit import config

MEASURE_FACE_BIN = config.ROOT / "scripts" / "measure_face"
SEGMENT_PERSON_BIN = config.ROOT / "scripts" / "segment_person"

ORPHAN_WORDS = {"to", "of", "the", "a", "an", "in", "for", "and", "or", "with", "on", "at", "by", "from", "that", "is"}
WB_LIGHT = "colortemperature=temperature=10500,eq=saturation=0.92:contrast=1.03:brightness=0.02"


def _probe_video(path: Path) -> dict[str, Any]:
    out = subprocess.check_output(
        [
            "ffprobe", "-v", "error", "-select_streams", "v:0",
            "-show_entries", "stream=width,height,r_frame_rate:format=duration",
            "-of", "json", str(path),
        ],
        text=True,
    )
    j = json.loads(out)
    s = (j.get("streams") or [{}])[0]
    f = j.get("format") or {}
    return {
        "width": int(s.get("width") or 0),
        "height": int(s.get("height") or 0),
        "duration_s": float(f.get("duration") or 0.0),
    }


def _master_audio(src_mp4: Path, work_dir: Path) -> Path:
    """Master dialogue locally to -13.5 LUFS / -1.0 dBTP via ffmpeg."""
    out_wav = work_dir / "mastered_social.wav"
    if out_wav.exists() and out_wav.stat().st_size > 10_000:
        return out_wav

    af = (
        "highpass=f=85,"
        "acompressor=threshold=-20dB:ratio=3:attack=8:release=120:makeup=2,"
        "loudnorm=I=-13.5:TP=-1.0:LRA=8"
    )
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-i", str(src_mp4), "-vn", "-af", af, "-ar", "48000", "-ac", "2", str(out_wav)],
        check=True,
        timeout=120,
    )
    return out_wav


def _transcribe_words(audio_wav: Path, work_dir: Path) -> list[dict[str, Any]]:
    cache_json = work_dir / "words_transcript.json"
    if cache_json.exists():
        return json.loads(cache_json.read_text())

    wav16 = work_dir / "whisper_16k.wav"
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-i", str(audio_wav), "-ac", "1", "-ar", "16000", "-acodec", "pcm_s16le", str(wav16)],
        check=True,
        timeout=45,
    )
    res = mlx_whisper.transcribe(
        str(wav16),
        path_or_hf_repo=config.DEFAULT_WHISPER_MODEL,
        word_timestamps=True,
        language="en",
    )
    wav16.unlink(missing_ok=True)

    words: list[dict[str, Any]] = []
    for seg in res.get("segments") or []:
        for w in seg.get("words") or []:
            txt = (w.get("word") or "").strip()
            if txt:
                words.append({"word": txt, "start": float(w["start"]), "end": float(w["end"])})
    cache_json.write_text(json.dumps(words, indent=2))
    return words


def _build_beats_and_captions(
    words: list[dict[str, Any]],
    total_dur: float,
    max_pause: float = 0.75,
) -> tuple[list[tuple[float, float]], list[tuple[float, float, str]]]:
    """Trim dead stalls > max_pause with 85ms head / 135ms tail pads and build orphan-free caption chunks."""
    if not words:
        return [(0.0, total_dur)], [(0.0, total_dur, "")]

    beats_words: list[list[dict[str, Any]]] = [[words[0]]]
    for w in words[1:]:
        prev = beats_words[-1][-1]
        if (w["start"] - prev["end"]) > max_pause:
            beats_words.append([w])
        else:
            beats_words[-1].append(w)

    beats: list[tuple[float, float]] = []
    mapped_words: list[dict[str, Any]] = []
    cursor = 0.0

    for idx, bw in enumerate(beats_words):
        st = max(0.0, bw[0]["start"] - 0.085)
        en = min(total_dur, bw[-1]["end"] + 0.135)
        if beats and st < beats[-1][1]:
            st = beats[-1][1]
        if en - st < 0.25:
            continue
        beats.append((round(st, 3), round(en, 3)))
        offset = cursor - st
        for w in bw:
            mapped_words.append({
                "word": w["word"],
                "start": max(0.0, w["start"] + offset),
                "end": max(0.05, w["end"] + offset),
            })
        cursor += (en - st) - (0.024 if idx > 0 else 0.0)

    if not beats:
        return [(0.0, total_dur)], []

    chunks: list[tuple[float, float, str]] = []
    buf: list[dict[str, Any]] = []
    for i, w in enumerate(mapped_words):
        buf.append(w)
        clean_w = w["word"].lower().strip(".,!?;:\"'")
        ends_sent = w["word"].endswith((".", "!", "?"))
        pause_after = (i + 1 < len(mapped_words)) and ((mapped_words[i + 1]["start"] - w["end"]) > 0.35)
        at_limit = len(buf) >= 6
        ready = ends_sent or pause_after or (len(buf) >= 4 and clean_w not in ORPHAN_WORDS) or at_limit
        if ready and i + 1 < len(mapped_words):
            chunks.append((round(buf[0]["start"], 3), round(mapped_words[i + 1]["start"], 3), " ".join(x["word"] for x in buf)))
            buf = []
    if buf:
        chunks.append((round(buf[0]["start"], 3), round(cursor, 3), " ".join(x["word"] for x in buf)))

    return beats, chunks


def _splice_base(
    src_mp4: Path,
    audio_wav: Path,
    beats: list[tuple[float, float]],
    work_dir: Path,
    *,
    neutral_wb: bool = False,
) -> tuple[Path, Path, float]:
    base_vid = work_dir / "spliced_aroll.mp4"
    base_aud = work_dir / "spliced_audio.wav"
    vf_extra = f"{WB_LIGHT}," if neutral_wb else ""

    v_parts: list[Path] = []
    a_parts: list[Path] = []
    for i, (st, en) in enumerate(beats):
        dur = round(en - st, 4)
        vp = work_dir / f"_seg_v_{i}.mp4"
        ap = work_dir / f"_seg_a_{i}.wav"
        subprocess.run(
            [
                "ffmpeg", "-y", "-v", "error",
                "-ss", f"{st:.3f}", "-t", f"{dur:.3f}", "-i", str(src_mp4),
                "-vf", f"{vf_extra}fps=30,format=yuv420p",
                "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "16", str(vp),
            ],
            check=True,
            timeout=120,
        )
        subprocess.run(
            [
                "ffmpeg", "-y", "-v", "error",
                "-ss", f"{st:.3f}", "-t", f"{dur:.3f}", "-i", str(audio_wav),
                "-ar", "48000", "-ac", "2", "-c:a", "pcm_s16le", str(ap),
            ],
            check=True,
            timeout=30,
        )
        v_parts.append(vp)
        a_parts.append(ap)

    if len(v_parts) == 1:
        v_parts[0].replace(base_vid)
        a_parts[0].replace(base_aud)
    else:
        clist = work_dir / "v_concat.txt"
        clist.write_text("\n".join(f"file '{p.resolve()}'" for p in v_parts) + "\n")
        subprocess.run(
            ["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(clist), "-c", "copy", str(base_vid)],
            check=True,
            timeout=90,
        )
        cmd = ["ffmpeg", "-y", "-v", "error"]
        for ap in a_parts:
            cmd.extend(["-i", str(ap)])
        fparts = []
        prev = "[0:a]"
        for i in range(1, len(a_parts)):
            nxt = f"[ax{i}]"
            fparts.append(f"{prev}[{i}:a]acrossfade=d=0.024:c1=qsin:c2=qsin{nxt}")
            prev = nxt
        raw_a = work_dir / "_raw_spliced.wav"
        cmd.extend(["-filter_complex", ";".join(fparts), "-map", prev, "-ar", "48000", "-ac", "2", str(raw_a)])
        subprocess.run(cmd, check=True, timeout=60)
        vdur = _probe_video(base_vid)["duration_s"]
        subprocess.run(
            ["ffmpeg", "-y", "-v", "error", "-i", str(raw_a), "-af", f"apad=whole_dur={vdur:.3f}", "-t", f"{vdur:.3f}", "-ar", "48000", "-ac", "2", str(base_aud)],
            check=True,
            timeout=30,
        )
        raw_a.unlink(missing_ok=True)

    return base_vid, base_aud, _probe_video(base_vid)["duration_s"]


def _measure_face(mp4: Path) -> dict[str, Any]:
    if not MEASURE_FACE_BIN.exists():
        meta = _probe_video(mp4)
        print(
            f"  [warn] Missing {MEASURE_FACE_BIN}. Run `swiftc -O scripts/measure_face.swift -o scripts/measure_face` for Vision face measurement; using center fallback.",
            flush=True,
        )
        return {"width": meta["width"], "height": meta["height"], "found": False, "eye_x": 0.5, "eye_y": 0.38, "face_h": 0.24, "hair_y": 0.28}
    out = subprocess.check_output([str(MEASURE_FACE_BIN), str(mp4)], text=True, timeout=30)
    return json.loads(out)


def _feather_mask(path: Path, w: int, h: int, top_fade: int = 0, bot_fade: int = 0) -> Path:
    im = Image.new("L", (w, h), 255)
    px = im.load()
    for y in range(h):
        a = 255
        if top_fade > 0 and y < top_fade:
            a = int(round(255 * 0.5 * (1 - math.cos(math.pi * (y / top_fade)))))
        elif bot_fade > 0 and y >= h - bot_fade:
            a = int(round(255 * 0.5 * (1 - math.cos(math.pi * ((h - 1 - y) / bot_fade)))))
        if a != 255:
            for x in range(w):
                px[x, y] = a
    im.save(path)
    return path


def _prep_proof_image(proof_path: Path | None, out_png: Path, w: int, h: int, title_fallback: str) -> Path:
    if proof_path and proof_path.exists():
        ext = proof_path.suffix.lower()
        if ext in (".mp4", ".mov", ".m4v", ".webm"):
            subprocess.run(
                ["ffmpeg", "-y", "-v", "error", "-ss", "0.5", "-i", str(proof_path), "-frames:v", "1", str(out_png)],
                check=True,
                timeout=30,
            )
            return out_png
        im = Image.open(proof_path).convert("RGBA")
        im.save(out_png)
        return out_png

    html_doc = f"""<!doctype html><html><head><meta charset="utf-8"><style>
      * {{ box-sizing:border-box; margin:0; padding:0; }}
      body {{ width:{w}px; height:{h}px; background:#F5F6F8; color:#111318; font-family:-apple-system,BlinkMacSystemFont,'Helvetica Neue',sans-serif; padding:44px; display:flex; align-items:center; justify-content:center; }}
      .card {{ width:100%; background:#FFF; border:1px solid #E2E5EE; border-radius:22px; padding:40px; box-shadow:0 16px 40px rgba(15,23,42,0.08); }}
      .k {{ font-size:20px; font-weight:700; color:#2563EB; text-transform:uppercase; margin-bottom:10px; }}
      h2 {{ font-size:38px; font-weight:800; line-height:1.15; }}
    </style></head><body><div class="card"><div class="k">Proof Visual</div><h2>{html.escape(title_fallback)}</h2></div></body></html>"""
    with sync_playwright() as p:
        try:
            b = p.chromium.launch(channel="chrome", headless=True)
        except Exception:
            b = p.chromium.launch(headless=True)
        pg = b.new_page(viewport={"width": w, "height": h})
        pg.set_content(html_doc, wait_until="load")
        pg.screenshot(path=str(out_png))
        b.close()
    return out_png


def _render_overlays(style: str, hook: str, chunks: list[tuple[float, float, str]], work_dir: Path, p1: Path | None, p2: Path | None) -> tuple[Path | None, list[tuple[Path, float, float]]]:
    ov_dir = work_dir / "overlays"
    ov_dir.mkdir(parents=True, exist_ok=True)
    stroke_css = "paint-order: stroke fill; -webkit-text-stroke: 7px #000000; text-shadow: 0 3px 10px rgba(0,0,0,0.45);"
    thin_css = "paint-order: stroke fill; -webkit-text-stroke: 5px #000000; text-shadow: 0 2px 6px rgba(0,0,0,0.45);"

    hook_png: Path | None = None
    cap_items: list[tuple[Path, float, float]] = []

    with sync_playwright() as p:
        try:
            b = p.chromium.launch(channel="chrome", headless=True)
        except Exception:
            b = p.chromium.launch(headless=True)
        pg = b.new_page(viewport={"width": 1080, "height": 1920})

        if style == "A" and hook:
            hook_html = f"""<div style="position:absolute;top:240px;left:96px;right:96px;text-align:center;">
              <span style="background:#FFFFFF;color:#111111;font-family:-apple-system,BlinkMacSystemFont,'Helvetica Neue',sans-serif;
                           font-size:34px;font-weight:700;padding:8px 20px;border-radius:12px;line-height:1.45;
                           box-decoration-break:clone;-webkit-box-decoration-break:clone;">{html.escape(hook)}</span></div>"""
            hook_png = ov_dir / "hook.png"
            pg.set_content(f"<!doctype html><html><body style='margin:0;width:1080px;height:1920px;background:transparent;position:relative;'>{hook_html}</body></html>")
            pg.screenshot(path=str(hook_png), omit_background=True)
        elif style == "C" and (hook or p1 or p2):
            pill = f"""<div style="position:absolute;top:245px;left:96px;right:96px;text-align:center;">
              <span style="background:#0E0E10;color:#FFFFFF;font-family:-apple-system,BlinkMacSystemFont,'Helvetica Neue',sans-serif;
                           font-size:34px;font-weight:600;padding:8px 20px;border-radius:12px;line-height:1.45;
                           box-decoration-break:clone;-webkit-box-decoration-break:clone;">{html.escape(hook.lower())}</span></div>""" if hook else ""
            c1 = f"<img src='data:image/png;base64,{base64.b64encode(p1.read_bytes()).decode()}' style='position:absolute;top:535px;left:34px;width:220px;height:220px;object-fit:cover;border-radius:14px;box-shadow:0 12px 28px rgba(0,0,0,0.35);'>" if p1 else ""
            c2 = f"<img src='data:image/png;base64,{base64.b64encode(p2.read_bytes()).decode()}' style='position:absolute;top:535px;right:34px;width:220px;height:220px;object-fit:cover;border-radius:14px;box-shadow:0 12px 28px rgba(0,0,0,0.35);'>" if p2 else ""
            hook_png = ov_dir / "hook.png"
            pg.set_content(f"<!doctype html><html><body style='margin:0;width:1080px;height:1920px;background:transparent;position:relative;'>{pill}{c1}{c2}</body></html>")
            pg.screenshot(path=str(hook_png), omit_background=True)

        for idx, (st, en, txt) in enumerate(chunks):
            if not txt.strip():
                continue
            if style == "A":
                body = f"""<div style="position:absolute;top:1365px;left:110px;right:110px;display:flex;justify-content:center;">
                  <div style="font-family:-apple-system,BlinkMacSystemFont,'Helvetica Neue',sans-serif;font-size:32px;font-weight:700;color:#FFF;text-align:center;line-height:1.25;text-wrap:balance;{thin_css}">{html.escape(txt)}</div></div>"""
            elif style == "B":
                body = f"""<div style="position:absolute;top:1215px;left:100px;right:100px;display:flex;justify-content:center;">
                  <div style="font-family:-apple-system,BlinkMacSystemFont,'Helvetica Neue',sans-serif;font-size:42px;font-weight:800;color:#FFF;text-align:center;line-height:1.22;text-wrap:balance;{stroke_css}">{html.escape(txt)}</div></div>"""
            elif style == "C":
                body = f"""<div style="position:absolute;top:1235px;left:120px;right:120px;display:flex;justify-content:center;">
                  <div style="font-family:-apple-system,BlinkMacSystemFont,'Helvetica Neue',sans-serif;font-size:28px;font-weight:500;color:#FFF;text-align:center;line-height:1.25;text-wrap:balance;text-shadow:0 2px 8px rgba(0,0,0,0.92);">{html.escape(txt.lower().rstrip('.'))}</div></div>"""
            else:
                body = f"""<div style="position:absolute;top:945px;left:100px;right:100px;display:flex;justify-content:center;">
                  <div style="font-family:-apple-system,BlinkMacSystemFont,'Helvetica Neue',sans-serif;font-size:40px;font-weight:800;color:#FFF;text-align:center;line-height:1.2;text-wrap:balance;{stroke_css}">{html.escape(txt)}</div></div>"""
            png = ov_dir / f"cap_{idx}.png"
            pg.set_content(f"<!doctype html><html><body style='margin:0;width:1080px;height:1920px;background:transparent;position:relative;'>{body}</body></html>")
            pg.screenshot(path=str(png), omit_background=True)
            cap_items.append((png, st, en))

        b.close()
    return hook_png, cap_items


def _compute_crop_placement(face: dict[str, Any], target_eye_y: float, target_face_h: float) -> dict[str, int]:
    sw, sh = face["width"], face["height"]
    f_h = max(face["face_h"], 0.10)
    eye_y_px = face["eye_y"] * sh
    eye_x_px = face["eye_x"] * sw

    desired_face_px = target_face_h * 1920.0
    src_face_px = f_h * sh
    scale = desired_face_px / max(src_face_px, 1.0)
    cw = int(round(1080.0 / scale))
    cw = min(sw, max(400, cw - (cw % 2)))
    scale = 1080.0 / cw

    cx = int(round(eye_x_px - cw * 0.5))
    cx = max(0, min(sw - cw, cx))

    desired_eye_out = target_eye_y * 1920.0
    max_ch = min(sh, int(round(1920.0 / scale)))
    max_ch -= max_ch % 2
    ideal_cy = int(round(eye_y_px - desired_eye_out / scale))
    if ideal_cy >= 0 and ideal_cy + max_ch <= sh:
        return {"cw": cw, "ch": max_ch, "cx": cx, "cy": ideal_cy, "out_w": 1080, "out_h": 1920, "ov_y": 0}

    cy = max(0, ideal_cy)
    ch = sh - cy
    ch -= ch % 2
    out_h = int(round(ch * scale))
    out_h -= out_h % 2
    ov_y = max(0, int(round(desired_eye_out - (eye_y_px - cy) * scale)))
    return {"cw": cw, "ch": ch, "cx": cx, "cy": cy, "out_w": 1080, "out_h": min(1920 - ov_y, out_h), "ov_y": ov_y}


def run_autocut(
    *,
    aroll: Path,
    style: str,
    hook: str = "",
    proof1: Path | None = None,
    proof2: Path | None = None,
    max_pause: float = 0.75,
    trim_start: float | None = None,
    trim_end: float | None = None,
    neutral_wb: bool = False,
    out_dir: Path | None = None,
) -> dict[str, Any]:
    style = style.upper()
    if style not in ("A", "B", "C", "D"):
        raise ValueError("style must be one of A, B, C, D")

    work_dir = out_dir or (config.DATA_DIR / "cuts" / f"{aroll.stem}_style_{style}")
    work_dir.mkdir(parents=True, exist_ok=True)

    src_mp4 = aroll
    if trim_start is not None or trim_end is not None:
        trimmed = work_dir / "trimmed_input.mp4"
        cmd = ["ffmpeg", "-y", "-v", "error"]
        if trim_start is not None:
            cmd.extend(["-ss", f"{trim_start:.3f}"])
        if trim_end is not None:
            cmd.extend(["-t", f"{max(0.5, trim_end - (trim_start or 0.0)):.3f}"])
        cmd.extend(["-i", str(aroll), "-c:v", "libx264", "-preset", "veryfast", "-crf", "16", "-c:a", "aac", "-b:a", "192k", str(trimmed)])
        subprocess.run(cmd, check=True, timeout=120)
        src_mp4 = trimmed

    meta = _probe_video(src_mp4)
    print(f"[1/5] Mastering audio ({src_mp4.name}, {meta['duration_s']:.1f}s)...", flush=True)
    aud_wav = _master_audio(src_mp4, work_dir)

    print("[2/5] Transcribing & trimming dead stalls...", flush=True)
    words = _transcribe_words(aud_wav, work_dir)
    beats, chunks = _build_beats_and_captions(words, meta["duration_s"], max_pause=max_pause)
    base_vid, base_aud, dur = _splice_base(src_mp4, aud_wav, beats, work_dir, neutral_wb=neutral_wb)

    print(f"[3/5] Measuring face geometry & prepping Style {style} assets...", flush=True)
    face = _measure_face(base_vid)

    targets = {
        "A": (0.585, 0.160),
        "B": (0.270, 0.330),
        "C": (0.405, 0.215),
        "D": (0.672, 0.162),
    }
    geom = _compute_crop_placement(face, *targets[style])

    p1_png = _prep_proof_image(proof1, work_dir / "proof1.png", 960, 560, hook or "Build Proof") if (proof1 or style in ("A", "B", "D")) else None
    p2_png = _prep_proof_image(proof2, work_dir / "proof2.png", 960, 560, "System Diagram") if (proof2 or style == "D") else None
    hook_png, cap_items = _render_overlays(style, hook, chunks, work_dir, p1_png, p2_png)

    print(f"[4/5] Compiling 1080x1920 Style {style} Reel (dur={dur:.2f}s)...", flush=True)
    out_mp4 = work_dir / f"final_style_{style}_9x16.mp4"
    inputs: list[list[str]] = [["-i", str(base_vid)], ["-i", str(base_aud)]]
    parts: list[str] = []

    if style == "D":
        if not SEGMENT_PERSON_BIN.exists():
            raise RuntimeError(f"Style D requires {SEGMENT_PERSON_BIN}. Compile via: swiftc -O scripts/segment_person.swift -o scripts/segment_person")
        d_fg = work_dir / "d_fg.mp4"
        d_matte = work_dir / "d_matte.mp4"
        fg_y = max(960, min(1150, geom["ov_y"] if geom["ov_y"] > 0 else 990))
        fg_h = 1920 - fg_y
        fg_h -= fg_h % 2
        ch_d = min(geom["ch"], int(round(fg_h * geom["cw"] / 1080.0)))
        ch_d = max(2, ch_d - (ch_d % 2))
        room_cy = max(0, min(fg_h - 600, 1320 - fg_y))
        subprocess.run(
            [
                "ffmpeg", "-y", "-v", "error", "-i", str(base_vid),
                "-vf", f"crop={geom['cw']}:{ch_d}:{geom['cx']}:{geom['cy']},scale=1080:{fg_h},setsar=1,fps=30,format=yuv420p",
                "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "16", str(d_fg),
            ],
            check=True,
            timeout=120,
        )
        subprocess.run([str(SEGMENT_PERSON_BIN), str(d_fg), str(d_matte)], check=True, timeout=180)
        arch_mask = work_dir / "arch_mask.png"
        im = Image.new("L", (1080, 600), 0)
        ImageDraw.Draw(im).rounded_rectangle([0, 0, 1079, 760], radius=130, fill=255)
        im.save(arch_mask)

        card1 = work_dir / "d_card1.png"
        card2 = work_dir / "d_card2.png"
        for src_p, dst_c in ((p1_png, card1), (p2_png, card2)):
            c_bg = Image.new("RGB", (1080, 1240), (245, 246, 248))
            if src_p and src_p.exists():
                im_p = Image.open(src_p).convert("RGB")
                im_p.thumbnail((940, 720), Image.Resampling.LANCZOS)
                c_bg.paste(im_p, ((1080 - im_p.width) // 2, 180))
            c_bg.save(dst_c)

        inputs = [
            ["-i", str(d_fg)],
            ["-i", str(d_matte)],
            ["-loop", "1", "-framerate", "30", "-i", str(card1)],
            ["-loop", "1", "-framerate", "30", "-i", str(card2)],
            ["-loop", "1", "-framerate", "30", "-i", str(arch_mask)],
            ["-i", str(base_aud)],
        ]
        aud_idx = 5
        sw_t = round(dur * 0.50, 2)
        parts = [
            "color=c=#F5F6F8:s=1080x1920:r=30[bg]",
            f"[2:v][3:v]overlay=0:0:enable='gte(t,{sw_t})'[cards]",
            "[bg][cards]overlay=0:'round(6*sin(t*0.7))':shortest=1[l1]",
            "[0:v]split=2[room_src][subj_src]",
            f"[room_src]scale=1096:{fg_h}:flags=lanczos,crop=1080:600:'8+round(5*sin(t*0.65))':{room_cy},setsar=1,gblur=sigma=14,eq=brightness=-0.04:saturation=0.90,format=rgba[rc]",
            "[4:v]format=gray[am]",
            "[rc][am]alphamerge[l2]",
            "[l1][l2]overlay=0:1320:shortest=1[l12]",
            f"[subj_src]scale=1080:{fg_h},setsar=1,format=rgba[sr]",
            f"[1:v]scale=1080:{fg_h},setsar=1,format=gray,gblur=sigma=1.0[sm]",
            "[sr][sm]alphamerge[l3]",
            f"[l12][l3]overlay='round(-3*sin(t*0.65))':{fg_y}:shortest=1[v_scene]",
        ]
        cur_v = "[v_scene]"
    else:
        aud_idx = 1
        if geom["ov_y"] > 0:
            ch_fg = min(geom["ch"], int(round(geom["out_h"] * geom["cw"] / 1080.0)))
            ch_fg = max(2, ch_fg - (ch_fg % 2))
            mask_f = _feather_mask(work_dir / "fg_mask.png", 1080, geom["out_h"], top_fade=120, bot_fade=60 if (geom["ov_y"] + geom["out_h"] < 1900) else 0)
            m_idx = len(inputs)
            inputs.append(["-loop", "1", "-framerate", "30", "-i", str(mask_f)])
            parts = [
                "[0:v]split=2[bg_src][fg_src]",
                f"[bg_src]crop={geom['cw']}:{geom['ch']}:{geom['cx']}:{geom['cy']},scale=1080:1920,setsar=1,gblur=sigma=48,eq=brightness=-0.06[bg_room]",
                f"[fg_src]crop={geom['cw']}:{ch_fg}:{geom['cx']}:{geom['cy']},scale=1080:{geom['out_h']},setsar=1,format=rgba[fg_sharp]",
                f"[{m_idx}:v]format=gray[fm]",
                "[fg_sharp][fm]alphamerge[fg_soft]",
                f"[bg_room][fg_soft]overlay=0:{geom['ov_y']}:shortest=1[v_base]",
            ]
        else:
            parts = [
                f"[0:v]crop={geom['cw']}:{geom['ch']}:{geom['cx']}:{geom['cy']},scale=1080:1920,setsar=1[v_base]",
            ]
        cur_v = "[v_base]"

        if style == "A" and p1_png:
            p_idx = len(inputs)
            inputs.append(["-loop", "1", "-framerate", "30", "-i", str(p1_png)])
            c_end = round(dur * 0.68, 2)
            parts.append(f"[{p_idx}:v]scale=960:560:force_original_aspect_ratio=decrease[p1_sc]")
            parts.append(f"{cur_v}[p1_sc]overlay=60:380:shortest=1:enable='lt(t,{c_end})'[v_card]")
            cur_v = "[v_card]"
        elif style == "B" and p1_png:
            p_idx = len(inputs)
            inputs.append(["-loop", "1", "-framerate", "30", "-i", str(p1_png)])
            c_st, c_en = round(dur * 0.25, 2), round(dur * 0.65, 2)
            parts.append(f"[{p_idx}:v]scale=1134:2016:force_original_aspect_ratio=increase,crop=1080:1920:'24*sin(t*0.4)+24':'30*t/14'[b_cut]")
            parts.append(f"{cur_v}[b_cut]overlay=0:0:shortest=1:enable='between(t,{c_st},{c_en})'[v_card]")
            cur_v = "[v_card]"

    timed_ovs: list[tuple[Path, float, float]] = []
    if hook_png:
        h_end = round(dur * 0.68, 2) if style == "A" else round(min(5.5, dur * 0.55), 2)
        timed_ovs.append((hook_png, 0.0, h_end))
    timed_ovs.extend(cap_items)

    for j, (png, st, en) in enumerate(timed_ovs):
        idx = len(inputs)
        inputs.append(["-loop", "1", "-framerate", "30", "-i", str(png)])
        nxt = f"[ov_{j}]"
        parts.append(f"{cur_v}[{idx}:v]overlay=0:0:shortest=1:enable='between(t,{st:.3f},{en:.3f})'{nxt}")
        cur_v = nxt

    cmd = ["ffmpeg", "-y", "-v", "error"]
    for inp in inputs:
        cmd.extend(inp)
    cmd.extend([
        "-filter_complex", ";".join(parts),
        "-map", cur_v, "-map", f"{aud_idx}:a",
        "-t", f"{dur:.3f}",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "18",
        "-pix_fmt", "yuv420p", "-r", "30",
        "-c:a", "aac", "-b:a", "192k", "-ar", "48000",
        "-movflags", "+faststart", str(out_mp4),
    ])
    subprocess.run(cmd, check=True, timeout=240)

    print("[5/5] Generating QA contact sheet & cut report...", flush=True)
    qa_jpg = work_dir / "qa_contact_sheet.jpg"
    tmp_q = work_dir / "_qa"
    tmp_q.mkdir(exist_ok=True)
    tiles = []
    for i, frac in enumerate((0.05, 0.38, 0.78)):
        ts = max(0.2, min(dur - 0.2, dur * frac))
        tjpg = tmp_q / f"t_{i}.jpg"
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-ss", f"{ts:.2f}", "-i", str(out_mp4), "-frames:v", "1", "-q:v", "2", str(tjpg)], check=True, timeout=30)
        im = Image.open(tjpg).convert("RGB")
        im.thumbnail((360, 640), Image.Resampling.LANCZOS)
        tiles.append(im)
    sheet = Image.new("RGB", (3 * 360 + 4 * 12, 640 + 24), (15, 16, 20))
    for i, im in enumerate(tiles):
        sheet.paste(im, (12 + i * 372, 12))
    sheet.save(qa_jpg, quality=90)
    for f in tmp_q.glob("*"):
        f.unlink(missing_ok=True)
    tmp_q.rmdir()

    report = {
        "out_mp4": str(out_mp4),
        "qa_contact_sheet": str(qa_jpg),
        "style": style,
        "duration_s": round(dur, 2),
        "beats_kept": len(beats),
        "caption_chunks": len(chunks),
        "face_measured": face,
        "crop_geometry": geom,
    }
    (work_dir / "cut_report.json").write_text(json.dumps(report, indent=2))
    return report
