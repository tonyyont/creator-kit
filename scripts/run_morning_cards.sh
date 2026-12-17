#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export PATH="/opt/homebrew/bin:$HOME/.local/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"

cd "$ROOT"
TODAY="${CKIT_DATE_OVERRIDE:-$(date +%Y-%m-%d)}"

./bin/ckit weekly --date "$TODAY" --days 30 --top 15 --require-2sigma
./bin/ckit daily --date "$TODAY"
./bin/ckit cards --deck all --date "$TODAY" --send
./bin/ckit visualize --date "$TODAY"
