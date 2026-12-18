# Creator Kit — Portable Content Intelligence, Retention & Auto-Cut Stack

Everything needed to run a 100% local, zero-SaaS creator workflow on macOS:
1. **Pillar 1 — Hook Scout & Morning Signal Deck (`ckit backfill`, `mine`, `weekly`, `daily`, `cards`, `visualize`)**:
   Scans a custom niche creator cohort on TikTok, sifts `2σ` same-creator outliers against `1:1` median controls, runs blinded format teardowns + Fisher's exact lift, generates **5–10 daily artifact-bound prompt cards**, renders swipeable `1080×1620` mobile cards, texts/pushes them via iMessage/Slack/Telegram, and builds an interactive **Glass-Box Pipeline Visualizer** (`pipeline_explorer.html`).
2. **Pillar 2 — Loop Ledger Retention Compiler (`skills/loop-ledger` + `ckit punchup-lint`)**:
   Punches up rough scripts using the **9-Rule Loop Ledger** (every sentence closes an open loop and opens a real new question, verified by a blind second reader and mechanically linted before filming).
3. **Pillar 3 — Mood-Based Talking-Head Auto-Cut (`ckit cut`)**:
   One-command local `1080×1920` Reel compiler with EBU R128 loudness mastering (`-13.5 LUFS`), Apple Silicon `mlx-whisper` stall trimming (`85 ms` head / `135 ms` tail, `24 ms` equal-power crossfades), Apple Vision face framing / person segmentation, and 4 dialed-in visual styles (`A`, `B`, `C`, `D` — pick your 3 go-to moods).

---

## 5-Minute Quickstart

### Option A — Let Your Astra Agent Set Everything Up
Open your local Astra / AI coding agent inside this folder and paste the contents of [ASTRA_BOOTSTRAP_PROMPT.md](./ASTRA_BOOTSTRAP_PROMPT.md). It will run `./setup.sh`, ask for your niche & starter creator handles, install the 3 skills, and run your first end-to-end test.

### Option B — Manual Setup (macOS Apple Silicon)
```bash
# 1. Install system tools (if not already installed)
brew install ffmpeg yt-dlp python@3.12

# 2. Run idempotent bootstrap (creates .venv, installs Python deps, compiles Swift Vision tools, installs skills)
./setup.sh

# 3. Copy & edit your personal config
cp creator.example.yaml creator.yaml
# Edit creator.yaml with your niche, voice rules, starter TikTok handles, and delivery preference

# 4. Initialize database & check status
./bin/ckit init --seed-from-config
./bin/ckit status
```

---

## Daily & Weekly Commands

```bash
# Backfill posts from your active creator cohort & pair 2σ outliers with 1:1 median controls
./bin/ckit backfill --n 60 --workers 3

# Blinded multimodal teardown + Fisher lift + rebuild 7-format library
./bin/ckit mine --max-pairs 20

# Refresh weekly breakouts + generate 5–10 daily cards + render swipeable JPGs (add --send to push)
./bin/ckit weekly --days 30 --top 15 --require-2sigma
./bin/ckit daily --count 5 --note "what I worked on today"
./bin/ckit cards --deck all --max-breakouts 5

# Optional: sync cards & taste profile with Hookset (see UPGRADE_HOOKSET.md)
./bin/ckit enrich --tracked-only --backfill-n 60
./bin/ckit sync --deck all --date "$(date +%Y-%m-%d)"

# Open the interactive Glass-Box Pipeline Visualizer (Creators -> Videos -> 2σ Outliers -> Formats -> Cards)
./bin/ckit visualize
open data/pipeline_explorer.html

# Lint a Loop Ledger script JSON & export an HTML audit sheet
./bin/ckit punchup-lint examples/sample_loop_ledger.json --html data/sample_audit.html

# Auto-cut raw talking-head video into a postable 1080x1920 Reel (Styles A, B, C, or D)
./bin/ckit cut --aroll /path/to/raw.MP4 --style A --hook "How I fixed X in 20 minutes" --proof1 /path/to/screenshot.png

# Log 72h post telemetry & view your format scorecard
./bin/ckit log-result --date 2026-12-17 --platform instagram --format artifact_first_show_and_tell --style A --views 12400 --hold3s 62 --avg-watch 51 --saves 210 --shares 48
./bin/ckit scorecard
```

---

## The 3 Mood Formats (`ckit cut --style A|B|C|D`)

Pick the 3 styles that match your natural shooting moods (and keep the 4th in reserve):
- **Style A (`Desk Proof`):** Lower wide framing (`58.5%` eye-line, `16%` face height), clean white hook pill, floating upper browser/photo proof card, chest-level bold captions. Best for show-and-tell & playbooks.
- **Style B (`Handheld Flip-to-Proof`):** Raw selfie open (`27%` eye-line, no top pill) cutting to a full-bleed bright proof screen/screenshot at `25%–65%` runtime, bold stroked captions. Best for fast stories, receipts, and myth-busting.
- **Style C (`Minimal Walk / Hot Take`):** Wide shoulders (`40.5%` eye-line, `21.5%` face height), black hook pill, optional left/right corner proof thumbnails, understated lowercase captions. Best for outdoor walks and contrarian takes.
- **Style D (`Split-Canvas Diagram`):** Clean `#F5F6F8` top UI/diagram canvas with Apple Vision segmented foreground parallax arch (`67.2%` eye-line, `16.2%` face height). Best for deep system/how-it-works breakdowns.

---

## Optional: Connect Hookset (Two-Way Taste Sync)

Already running `creator-kit` and want a mobile-friendly web inbox to save/kill hooks, mute creators, and queue new accounts? Follow the 3-step guide in [UPGRADE_HOOKSET.md](./UPGRADE_HOOKSET.md). Set `HOOKSET_WEB_ONLY=1` when running `scripts/run_morning_cards.sh` to skip `--send` on `ckit cards` and push straight to Hookset.
