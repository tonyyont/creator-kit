# Creator Kit

Local-first, zero-SaaS content creation stack for macOS Apple Silicon:

1. **Pillar 1 — Hook Scout & Morning Signal Deck (`ckit backfill`, `mine`, `weekly`, `daily`, `cards`, `visualize`)**
   Tracks a custom cohort of niche TikTok creators, sifts `2σ` same-creator outliers against `1:1` median controls, runs blinded format teardowns + Fisher's exact lift, generates **5–10 daily artifact-bound prompt cards**, renders swipeable `1080×1620` mobile JPG cards (with optional iMessage / Slack / Telegram delivery), and builds an interactive **Glass-Box Pipeline Visualizer** (`pipeline_explorer.html`).
2. **Pillar 2 — Loop Ledger Retention Compiler (`skills/loop-ledger` + `ckit punchup-lint`)**
   Punches up rough scripts with the **9-Rule Loop Ledger** (every sentence closes an open question and opens a real new one, checked by a blind second reader and mechanically linted before filming).
3. **Pillar 3 — Mood-Based Talking-Head Auto-Cut (`ckit cut`)**
   One-command local `1080×1920` Reel compiler with EBU R128 loudness mastering (`-13.5 LUFS`), Apple Silicon `mlx-whisper` stall trimming (`85 ms` head / `135 ms` tail, `24 ms` equal-power crossfades), Apple Vision face framing / person segmentation, and 4 dialed-in visual styles (`A`, `B`, `C`, `D` — pick your 3 go-to moods).

---

## Quickest Start (Paste Into Your Local Astra / AI Agent)

Open your local Astra (or Claude Code / Codex / Antigravity) agent anywhere on your Mac and paste:

> Clone `https://github.com/tonyyont/creator-kit.git` into `~/creator-kit`, `cd ~/creator-kit`, read `START_HERE.md` and `creator.example.yaml`, then run `./setup.sh` to set up `.venv`, compile the Apple Vision Swift helpers, and install the `hook-scout`, `loop-ledger`, and `talking-head-edit` skills. Ask me 5 quick questions to configure `creator.yaml` for my niche, seed my starter creators, verify `ckit punchup-lint examples/sample_loop_ledger.json`, and run my first backfill + `ckit visualize` preview.

Full copy-paste instructions are also in [ASTRA_BOOTSTRAP_PROMPT.md](./ASTRA_BOOTSTRAP_PROMPT.md).

---

## Manual Setup (macOS Apple Silicon)

```bash
# 1. Prerequisites
brew install python@3.12 ffmpeg yt-dlp

# 2. Clone & bootstrap
git clone https://github.com/tonyyont/creator-kit.git ~/creator-kit
cd ~/creator-kit
./setup.sh

# 3. Configure your niche, voice, and creator watchlist
cp creator.example.yaml creator.yaml
# Edit creator.yaml, then initialize SQLite DB
./bin/ckit init --seed-from-config
./bin/ckit status
```

---

## Daily CLI Cheat Sheet

```bash
# Track & sift 2-sigma outliers from your watchlist
./bin/ckit backfill --n 60 --workers 3
./bin/ckit mine --max-pairs 20

# Generate weekly breakouts + 5-10 daily cards + swipeable JPGs (add --send to push)
./bin/ckit weekly --days 30 --top 15 --require-2sigma
./bin/ckit daily --count 5 --note "what I tested today"
./bin/ckit cards --deck all --max-breakouts 5

# Optional: two-way sync with Hookset web briefing app (see UPGRADE_HOOKSET.md)
./bin/ckit enrich --tracked-only --backfill-n 60
./bin/ckit sync --deck all --date "$(date +%Y-%m-%d)"

# Inspect full provenance funnel in browser
./bin/ckit visualize
open data/pipeline_explorer.html

# Lint a Loop Ledger script JSON & generate HTML audit sheet
./bin/ckit punchup-lint examples/sample_loop_ledger.json --html data/sample_audit.html

# Cut raw talking-head A-roll into a 1080x1920 Reel (Styles A, B, C, or D)
./bin/ckit cut --aroll /path/to/raw.MP4 --style A --hook "How I fixed X in 20 minutes" --proof1 /path/to/screenshot.png
```

See [START_HERE.md](./START_HERE.md) for full details on the 3 mood styles and configuration options, and [UPGRADE_HOOKSET.md](./UPGRADE_HOOKSET.md) for optional two-way Hookset sync.
