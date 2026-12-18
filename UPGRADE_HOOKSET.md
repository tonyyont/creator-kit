# Upgrading Creator Kit for Hookset

Hookset turns your daily `creator-kit` output into a swipeable web briefing deck with two-way taste feedback: **saved/filmed** hooks steer future daily prompts, **killed** posts and **muted** creators drop out of your weekly breakouts, and newly tracked creators flow back into your local collector.

Everything stays optional — if Hookset isn't configured, `creator-kit` works exactly as before.

---

## 3-Step Upgrade (Existing Users)

### 1. Pull the latest `creator-kit`
```bash
cd ~/creator-kit
git pull
```
*(No new Python packages required — `hookset_sync.py` uses stdlib HTTP + the existing Pillow install.)*

### 2. Create `.hookset.env` (already gitignored)
Create `~/creator-kit/.hookset.env` with your personal Hookset URL and ingest token:
```bash
HOOKSET_URL="https://your-hookset-deployment.vercel.app"
HOOKSET_INGEST_TOKEN="paste-your-personal-ingest-token"
HOOKSET_COHORT="builder"   # "builder" or "broad"
```
Hookset derives your workspace automatically from your Bearer token, so no workspace ID is needed in config.

You can also mirror non-secret defaults in `creator.yaml` under `hookset:`:
```yaml
hookset:
  url: ""                  # Optional fallback if HOOKSET_URL isn't set
  cohort: "builder"        # "builder" or "broad"
  token_env: "HOOKSET_INGEST_TOKEN"
  web_only: false
```

### 3. Sync your deck (and pull pending creators)
```bash
# Push today's rendered breakout + daily cards to Hookset
./bin/ckit sync --deck all --date "$(date +%Y-%m-%d)"

# Drain any pending TikTok creators you added in Hookset + prune muted handles
./bin/ckit enrich --tracked-only --backfill-n 60
```

Once `.hookset.env` exists (or `HOOKSET_INGEST_TOKEN` is exported), `scripts/run_morning_cards.sh` automatically runs:
- `./bin/ckit enrich --tracked-only --backfill-n 60` before `weekly`
- `./bin/ckit sync --date "$TODAY" --deck all` after `cards`

To use Hookset as your sole morning inbox and skip `--send` on `ckit cards`:
```bash
HOOKSET_WEB_ONLY=1 ./scripts/run_morning_cards.sh
```

---

## What Changes Automatically
- **`ckit weekly`**: Reads your Hookset taste profile and skips `muted_handles` and `killed_post_ids` before Whisper verification.
- **`ckit daily`**: Injects up to 6 saved/filmed exemplars and 6 killed examples into the prompt generator to steer tone and angle.
- **`ckit enrich`**: Fetches pending tracked creators, updates SQLite (`status='active'` when posts are found), reports `synced`/`failed` back to Hookset, prunes muted creators, and refreshes 2σ outlier pairs when new posts arrive.
- **`ckit sync`**: Uploads today's breakout and daily cards (with `<= 312×360` JPEG keyframes) in batches of 5 without overwriting any decisions you already made in Hookset.

---

## Copy-Paste Prompt for Your AI Agent

> Inside my `creator-kit` repo, pull the latest changes, read `UPGRADE_HOOKSET.md`, and help me connect Hookset: ask me for my `HOOKSET_URL`, `HOOKSET_INGEST_TOKEN`, and preferred `HOOKSET_COHORT` (`builder` or `broad`), write them to `.hookset.env` (verify `.hookset.env` is in `.gitignore`), verify `./bin/ckit sync --help` and `./bin/ckit enrich --help`, then run `./bin/ckit enrich --tracked-only --backfill-n 60` and `./bin/ckit sync --deck all`.
