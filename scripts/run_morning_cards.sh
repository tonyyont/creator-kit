#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export PATH="/opt/homebrew/bin:$HOME/.local/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"

cd "$ROOT"
TODAY="${CKIT_DATE_OVERRIDE:-$(date +%Y-%m-%d)}"

HAS_HOOKSET=0
if [[ -f "$ROOT/.hookset.env" || -n "${HOOKSET_INGEST_TOKEN:-}" ]]; then
  HAS_HOOKSET=1
fi

if [[ "$HAS_HOOKSET" -eq 1 ]]; then
  ./bin/ckit enrich --tracked-only --backfill-n 60 || true
fi

./bin/ckit weekly --date "$TODAY" --days 30 --top 15 --require-2sigma
./bin/ckit daily --date "$TODAY"

if [[ "${HOOKSET_WEB_ONLY:-0}" == "1" ]]; then
  ./bin/ckit cards --deck all --date "$TODAY"
else
  ./bin/ckit cards --deck all --date "$TODAY" --send
fi

if [[ "$HAS_HOOKSET" -eq 1 ]]; then
  ./bin/ckit sync --date "$TODAY" --deck all || true
fi

./bin/ckit visualize --date "$TODAY"
