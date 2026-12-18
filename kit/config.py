"""Configuration loader for Creator Kit (reads creator.yaml + env overrides)."""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG_PATH = ROOT / "creator.yaml"
EXAMPLE_CONFIG_PATH = ROOT / "creator.example.yaml"


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    out = dict(base)
    for k, v in (override or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = v
    return out


def load_settings() -> dict[str, Any]:
    """Load creator.example.yaml merged with creator.yaml (or CKIT_CONFIG)."""
    base: dict[str, Any] = {}
    if EXAMPLE_CONFIG_PATH.exists():
        base = yaml.safe_load(EXAMPLE_CONFIG_PATH.read_text()) or {}

    cfg_env = os.environ.get("CKIT_CONFIG", "").strip()
    cfg_path = Path(cfg_env).expanduser() if cfg_env else DEFAULT_CONFIG_PATH
    if cfg_path.exists():
        user_cfg = yaml.safe_load(cfg_path.read_text()) or {}
        base = _deep_merge(base, user_cfg)
    return base


SETTINGS = load_settings()

DATA_DIR = Path(os.environ.get("CKIT_DATA_DIR", str(ROOT / "data"))).expanduser()
DB_PATH = Path(os.environ.get("CKIT_DB_PATH", str(DATA_DIR / "studio.db"))).expanduser()
CLIPS_DIR = DATA_DIR / "clips"
BLIND_STRIPS_DIR = DATA_DIR / "blind_strips"

CREATOR_CFG = SETTINGS.get("creator", {})
COHORT_CFG = SETTINGS.get("cohort", {})
ARTIFACTS_CFG = SETTINGS.get("artifacts", {})
CARDS_CFG = SETTINGS.get("cards", {})
DELIVERY_CFG = SETTINGS.get("delivery", {})
HOOKSET_CFG = SETTINGS.get("hookset", {})
LLM_CFG = SETTINGS.get("llm", {})
EDITING_CFG = SETTINGS.get("editing", {})

COHORT_LABEL = str(CREATOR_CFG.get("cohort_label") or "My Creator Niche")
CREATOR_NAME = str(CREATOR_CFG.get("name") or "Creator")
CREATOR_AUDIENCE = str(CREATOR_CFG.get("audience") or "curious general viewers")
BANNED_WORDS: list[str] = list(CREATOR_CFG.get("banned_words") or [])
VOICE_RULES: list[str] = list(CREATOR_CFG.get("voice_rules") or [])
REMIX_CONTEXT = str(CREATOR_CFG.get("remix_context") or "Rewrite in a natural, conversational spoken voice.")

ARCHETYPES: dict[str, str] = dict(COHORT_CFG.get("archetypes") or {
    "storytime_commentary": "Relatable storytimes, observations, contrarian takes",
    "curiosity_explainer": "How-things-work, weird details, visual breakdowns",
    "tactical_playbook": "Step-by-step workflows, experiments, real numbers",
    "operator_log": "Behind-the-scenes building, tradeoffs, honest postmortems",
})

DEFAULT_WHISPER_MODEL = str(EDITING_CFG.get("whisper_model") or "mlx-community/whisper-base.en-mlx")
ACCENT_COLOR = str(CARDS_CFG.get("accent_color") or "#2563EB")


def ensure_dirs() -> None:
    for d in (DATA_DIR, CLIPS_DIR, BLIND_STRIPS_DIR):
        d.mkdir(parents=True, exist_ok=True)
