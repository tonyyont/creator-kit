#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT"

echo "[1/5] Checking macOS prerequisites..."
for cmd in python3 ffmpeg ffprobe; do
  if ! command -v "$cmd" >/dev/null 2>&1; then
    echo "ERROR: '$cmd' not found. Install via Homebrew (e.g., brew install python@3.12 ffmpeg yt-dlp)." >&2
    exit 1
  fi
done

PY_BIN="$(command -v python3.12 || command -v python3)"
echo "Using Python: $PY_BIN ($($PY_BIN --version))"

echo "[2/5] Creating virtual environment (.venv) & installing Python packages..."
if [[ ! -d "$ROOT/.venv" ]]; then
  "$PY_BIN" -m venv "$ROOT/.venv"
fi
"$ROOT/.venv/bin/python" -m pip install --upgrade pip >/dev/null
"$ROOT/.venv/bin/pip" install -r "$ROOT/requirements.txt"

echo "[3/5] Ensuring Playwright Chromium/Chrome browser is available..."
if ! "$ROOT/.venv/bin/python" -c "from playwright.sync_api import sync_playwright; p=sync_playwright().start(); b=p.chromium.launch(headless=True); b.close(); p.stop()" >/dev/null 2>&1; then
  "$ROOT/.venv/bin/playwright" install chromium || true
fi

echo "[4/5] Compiling Apple Vision Swift helpers (scripts/measure_face, scripts/segment_person)..."
if command -v swiftc >/dev/null 2>&1; then
  swiftc -O "$ROOT/scripts/measure_face.swift" -o "$ROOT/scripts/measure_face"
  swiftc -O "$ROOT/scripts/segment_person.swift" -o "$ROOT/scripts/segment_person"
  chmod +x "$ROOT/scripts/measure_face" "$ROOT/scripts/segment_person"
else
  echo "WARNING: swiftc not found (install Xcode Command Line Tools: xcode-select --install)." >&2
fi

echo "[5/5] Installing Astra / Claude / Codex skills..."
for skill_root in "$HOME/.agents/skills" "$HOME/.claude/skills"; do
  if [[ -d "$(dirname "$skill_root")" ]]; then
    mkdir -p "$skill_root"
    for sk in hook-scout loop-ledger talking-head-edit; do
      rm -rf "$skill_root/$sk"
      cp -R "$ROOT/skills/$sk" "$skill_root/$sk"
    done
    echo "  Installed skills to $skill_root"
  fi
done

if [[ ! -f "$ROOT/creator.yaml" ]]; then
  cp "$ROOT/creator.example.yaml" "$ROOT/creator.yaml"
  echo "Created starter $ROOT/creator.yaml — edit it with your niche, voice, and creator handles."
fi

chmod +x "$ROOT/bin/ckit" "$ROOT/scripts/run_morning_cards.sh"
echo ""
echo "Setup complete! Next:"
echo "  1. Edit creator.yaml"
echo "  2. ./bin/ckit init --seed-from-config"
echo "  3. ./bin/ckit punchup-lint examples/sample_loop_ledger.json"
