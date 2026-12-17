---
name: talking-head-edit
description: Turn raw talking-head A-roll into a postable 1080x1920 Reel using the dialed-in mood formats (Styles A, B, C, D) with automatic EBU R128 loudness mastering, Apple Silicon Whisper stall trimming, Apple Vision face framing, and safe-zone captions.
---

# Mood-Based Talking-Head Auto-Cut (`ckit cut`)

Use this skill whenever the user drops a raw talking-head video and wants it cut into a vertical `1080×1920` Reel.

## Choose the Mood Style Before Running

Ask the user (or read `creator.yaml -> editing.favorite_styles`) which of the dialed-in styles fits the clip:

| Style | Mood / Vibe | Framing & Visuals | Best Used When |
| :--- | :--- | :--- | :--- |
| **`A`** *(Desk Proof)* | Clean editorial show & tell | Lower wide face (`58.5%` eye-line, `16%` face height), white hook pill, floating upper browser/photo card, bold chest captions | Explaining a build, sharing a playbook, pointing to a screenshot or artifact |
| **`B`** *(Handheld Flip-to-Proof)* | Fast, raw, high-proof | Raw handheld open (`27%` eye-line, **no top pill**), full-bleed bright proof screen cutaway at `25%–65%`, heavy stroked captions | Stories, receipts, quick tests, myth-busting with one strong screenshot/clip |
| **`C`** *(Minimal Walk / Hot Take)* | Restrained, conversational | Wide shoulders (`40.5%` eye-line, `21.5%` face height), black lowercase hook pill, optional 2 corner proof thumbnails, subtle lowercase captions | Walking outside, candid confessions, contrarian takes without heavy B-roll |
| **`D`** *(Split-Canvas Diagram)* | Polished visual explainer | Light `#F5F6F8` top UI/diagram canvas + Apple Vision segmented foreground parallax arch (`67.2%` eye-line, `16.2%` face height) | System breakdowns or tutorials backed by 1–2 diagrams (`--proof1`, `--proof2`) |

## Execution Workflow

1. **Confirm inputs:** raw A-roll path, chosen style (`A|B|C|D`), concise hook text (empty for Style `B`), and optional `--proof1` / `--proof2` images or clips.
2. **Run the compiler:**
   ```bash
   ./bin/ckit cut \
     --aroll /path/to/raw.MP4 \
     --style A \
     --hook "Your crisp hook line" \
     --proof1 /path/to/proof.png
   ```
   Useful optional flags:
   - `--max-pause 0.75` (default; raise to `0.95` for slower reflective cadence, lower to `0.55` for snappy social cuts)
   - `--trim-start <sec> --trim-end <sec>` (if raw clip has camera setup/walk-away at start/end)
   - `--neutral-wb` (subtle cool-neutral correction for warm indoor tungsten footage)
3. **Mandatory Visual QA:** Immediately inspect `qa_contact_sheet.jpg` (path returned in JSON output) using `read_file` to verify:
   - Face and eyes sit cleanly inside the frame without clipping chin or forehead.
   - Captions stay inside the `1080×1920` safe zone and never collide with hook pills or proof cards.
4. **Deliver** clickable links to `final_style_<X>_9x16.mp4`, `qa_contact_sheet.jpg`, and `cut_report.json`.
