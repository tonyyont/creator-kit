"""Clip download, ffmpeg scene/contact-strip extraction, and local mlx-whisper transcription."""
from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont
import mlx_whisper

from kit import config


def download_clip(post: dict[str, Any], out_path: Path) -> Path:
    """Download video MP4 via yt-dlp (skipping if already present and valid)."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    if out_path.exists() and out_path.stat().st_size > 20_000:
        return out_path

    if out_path.exists():
        out_path.unlink(missing_ok=True)

    url = post.get("video_url") or post["url"]
    cmd = [
        "yt-dlp",
        "--ignore-config",
        "--no-warnings",
        "--no-playlist",
        "-f",
        "best[height<=1080][ext=mp4]/best[ext=mp4]/best",
        "--merge-output-format",
        "mp4",
        "-o",
        str(out_path),
        url,
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    if proc.returncode != 0 or not out_path.exists() or out_path.stat().st_size < 10_000:
        if url != post["url"]:
            cmd[-1] = post["url"]
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
        if proc.returncode != 0 or not out_path.exists() or out_path.stat().st_size < 10_000:
            raise RuntimeError(f"yt-dlp failed for {post['url']}: {(proc.stderr or proc.stdout)[-250:]}")
    return out_path


def probe_video(mp4_path: Path) -> dict[str, Any]:
    out = subprocess.check_output(
        [
            "ffprobe",
            "-v",
            "error",
            "-select_streams",
            "v:0",
            "-show_entries",
            "stream=width,height,r_frame_rate:format=duration",
            "-of",
            "json",
            str(mp4_path),
        ],
        text=True,
    )
    data = json.loads(out)
    stream = (data.get("streams") or [{}])[0]
    fmt = data.get("format") or {}
    return {
        "duration_s": round(float(fmt.get("duration") or 0.0), 2),
        "width": int(stream.get("width") or 0),
        "height": int(stream.get("height") or 0),
    }


def detect_scene_cuts(mp4_path: Path, duration_s: float, threshold: float = 0.28) -> dict[str, Any]:
    """Detect visual shot cuts using ffmpeg's scene score filter."""
    proc = subprocess.run(
        [
            "ffmpeg",
            "-v",
            "info",
            "-i",
            str(mp4_path),
            "-vf",
            f"select='gt(scene,{threshold})',showinfo",
            "-f",
            "null",
            "-",
        ],
        capture_output=True,
        text=True,
        timeout=90,
    )
    pts = [float(m.group(1)) for m in re.finditer(r"pts_time:([0-9]+(?:\.[0-9]+)?)", proc.stderr)]
    deduped: list[float] = []
    for t in pts:
        if not deduped or (t - deduped[-1]) >= 0.35:
            deduped.append(round(t, 2))
    shot_count = len(deduped) + 1
    avg_shot_len = round(duration_s / max(shot_count, 1), 2) if duration_s > 0 else 0.0
    return {
        "cut_timestamps": deduped,
        "cut_count": len(deduped),
        "shot_count": shot_count,
        "avg_shot_len_s": avg_shot_len,
    }


def build_contact_strip(
    mp4_path: Path,
    strip_path: Path,
    duration_s: float,
    *,
    header_label: str = "",
) -> Path:
    """Extract 5 key frames into a clean horizontal contact strip."""
    strip_path.parent.mkdir(parents=True, exist_ok=True)
    dur = max(duration_s, 2.0)
    raw_times = [0.05, min(1.5, dur * 0.15), min(3.5, dur * 0.28), dur * 0.50, min(dur - 0.3, dur * 0.78)]
    times: list[float] = []
    for idx, t in enumerate(raw_times):
        t_clamped = max(0.05, min(t, max(dur - 0.15, 0.1)))
        if times and t_clamped <= times[-1] + 0.15:
            t_clamped = min(times[-1] + max((dur - times[-1]) / max(5 - idx, 1), 0.15), max(dur - 0.1, 0.2))
        times.append(round(t_clamped, 2))

    tmp_dir = strip_path.parent / f".tmp_{strip_path.stem}"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    tiles: list[tuple[float, Image.Image]] = []

    try:
        for i, ts in enumerate(times):
            frame_file = tmp_dir / f"f_{i}.jpg"
            subprocess.run(
                [
                    "ffmpeg",
                    "-y",
                    "-v",
                    "error",
                    "-ss",
                    f"{ts:.2f}",
                    "-i",
                    str(mp4_path),
                    "-frames:v",
                    "1",
                    "-q:v",
                    "3",
                    str(frame_file),
                ],
                check=True,
                timeout=30,
            )
            if frame_file.exists():
                im = Image.open(frame_file).convert("RGB")
                tile_w, tile_h = 288, 512
                im.thumbnail((tile_w, tile_h), Image.Resampling.LANCZOS)
                canvas = Image.new("RGB", (tile_w, tile_h), (18, 18, 22))
                ox = (tile_w - im.width) // 2
                oy = (tile_h - im.height) // 2
                canvas.paste(im, (ox, oy))
                tiles.append((ts, canvas))

        if not tiles:
            raise RuntimeError(f"No frames extracted from {mp4_path}")

        pad = 10
        header_h = 34 if header_label else 0
        total_w = len(tiles) * 288 + (len(tiles) + 1) * pad
        total_h = header_h + 512 + 2 * pad
        sheet = Image.new("RGB", (total_w, total_h), (15, 16, 20))
        draw = ImageDraw.Draw(sheet)
        font = ImageFont.load_default()

        if header_label:
            draw.text((pad, 10), header_label[:140], fill=(235, 235, 240), font=font)

        for idx, (ts, tile) in enumerate(tiles):
            x = pad + idx * (288 + pad)
            y = header_h + pad
            sheet.paste(tile, (x, y))
            badge = f"{ts:.1f}s"
            draw.rectangle([x + 6, y + 6, x + 54, y + 24], fill=(12, 12, 16))
            draw.text((x + 11, y + 9), badge, fill=(255, 210, 100), font=font)

        sheet.save(strip_path, quality=88)
    finally:
        for f in tmp_dir.glob("*"):
            f.unlink(missing_ok=True)
        tmp_dir.rmdir()
    return strip_path


def transcribe_clip(mp4_path: Path, model_repo: str = config.DEFAULT_WHISPER_MODEL) -> dict[str, Any]:
    """Transcribe locally via mlx-whisper and compute WPM + spoken hook."""
    wav_path = mp4_path.with_suffix(".16k.wav")
    try:
        subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-v",
                "error",
                "-i",
                str(mp4_path),
                "-vn",
                "-ac",
                "1",
                "-ar",
                "16000",
                "-acodec",
                "pcm_s16le",
                str(wav_path),
            ],
            check=True,
            timeout=45,
        )
        res = mlx_whisper.transcribe(
            str(wav_path),
            path_or_hf_repo=model_repo,
            language="en",
            word_timestamps=False,
        )
    finally:
        wav_path.unlink(missing_ok=True)

    full_text = (res.get("text") or "").strip()
    segments = res.get("segments") or []
    hook_segs = [s.get("text", "").strip() for s in segments if float(s.get("start") or 0) <= 8.5]
    spoken_hook = " ".join(hook_segs).strip()
    if not spoken_hook and full_text:
        spoken_hook = " ".join(full_text.split()[:26])

    words = len(re.findall(r"\b\w+\b", full_text))
    speech_span = max((float(segments[-1]["end"]) - float(segments[0]["start"])) if segments else 0.0, 1.0)
    wpm = int(round((words / speech_span) * 60.0)) if words >= 4 else 0

    return {
        "text": full_text,
        "spoken_hook": spoken_hook,
        "transcript_head": " ".join(full_text.split()[:70]),
        "word_count": words,
        "wpm": wpm,
    }


def analyze_clip(
    post: dict[str, Any],
    mp4_path: Path,
    strip_path: Path,
    *,
    header_label: str = "",
    whisper_model: str = config.DEFAULT_WHISPER_MODEL,
) -> dict[str, Any]:
    """Download if needed, probe, detect cuts, render 5-frame strip, and transcribe locally."""
    download_clip(post, mp4_path)
    meta = probe_video(mp4_path)
    cuts = detect_scene_cuts(mp4_path, meta["duration_s"])
    build_contact_strip(mp4_path, strip_path, meta["duration_s"], header_label=header_label)
    tx = transcribe_clip(mp4_path, model_repo=whisper_model)
    return {
        "post_id": post["post_id"],
        "url": post["url"],
        "mp4_path": str(mp4_path),
        "strip_path": str(strip_path),
        **meta,
        **cuts,
        **tx,
    }
