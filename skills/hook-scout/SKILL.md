---
name: hook-scout
description: Run the daily & weekly Hook Scout pipeline: track niche creators, sift 2-sigma same-creator outliers against 1:1 median controls, mine format blueprints, generate 5-10 daily cards, push mobile swipe decks, and inspect provenance in the Glass-Box Pipeline Explorer.
---

# Hook Scout — Daily Niche Outlier & Prompt Pipeline

Use this skill whenever the user asks for daily hook prompts, niche competitor research, outlier videos, or the pipeline visualization.

## Core Commands (Run from the `creator-kit-handoff` repo root)

1. **Seed or add creators to watch:**
   ```bash
   ./bin/ckit add-creator <handle> --tag <archetype>
   ./bin/ckit backfill --n 60 --workers 3
   ```
2. **Mine blinded traits & rebuild the 7-format library:**
   ```bash
   ./bin/ckit mine --max-pairs 20
   ```
3. **Refresh breakouts + generate 5–10 daily cards + render mobile swipe JPGs:**
   ```bash
   ./bin/ckit weekly --days 30 --top 15 --require-2sigma
   ./bin/ckit daily --count 5 --note "<optional focus>"
   ./bin/ckit cards --deck all --max-breakouts 5   # add --send to push via configured channel
   ```
4. **Build & open the Glass-Box Pipeline Visualizer:**
   ```bash
   ./bin/ckit visualize
   ```
   Then share `data/pipeline_explorer.html` so the user can inspect every step:
   `Creators Drawn From` → `Videos Scanned vs Median` → `2σ Outperformers Sifted` → `Format Lift & Blueprints` → `Daily Cards & Breakouts`.

## Rules
- Never fabricate outlier metrics or post URLs; read directly from `data/studio.db`, `data/weekly/<date>/weekly_breakouts.json`, and `data/daily/<date>/prompts.md`.
- Ground daily cards in real local notes/projects (`creator.yaml -> artifacts`) and the user's stated voice rules.
- Share clickable links to `prompts.html`, `weekly_breakouts.html`, `qa_daily.jpg`, and `pipeline_explorer.html` as soon as they land.
