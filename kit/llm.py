"""Pluggable LLM prompt runner for local CLIs (claude, agy) or direct HTTP APIs."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import urllib.request
from typing import Any

from kit import config


def _run_cli(cmd: list[str], prompt: str, timeout: int) -> str:
    proc = subprocess.run(
        [*cmd, prompt],
        capture_output=True,
        text=True,
        cwd="/tmp",
        timeout=timeout,
    )
    if proc.returncode != 0:
        raise RuntimeError((proc.stderr or proc.stdout)[-300:])
    return proc.stdout.strip()


def _call_anthropic_api(prompt: str, model: str, timeout: int) -> str:
    api_key = os.environ.get("ANTHROPIC_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("ANTHROPIC_API_KEY not set")
    model_id = "claude-sonnet-4-20250514" if "sonnet" in model else model
    body = json.dumps({
        "model": model_id,
        "max_tokens": 4096,
        "messages": [{"role": "user", "content": prompt}],
    }).encode("utf-8")
    req = urllib.request.Request(
        "https://api.anthropic.com/v1/messages",
        data=body,
        headers={
            "x-api-key": api_key,
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    blocks = data.get("content") or []
    return "\n".join(b.get("text", "") for b in blocks if b.get("type") == "text").strip()


def _call_gemini_api(prompt: str, timeout: int) -> str:
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY not set")
    url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent?key={api_key}"
    body = json.dumps({"contents": [{"parts": [{"text": prompt}]}]}).encode("utf-8")
    req = urllib.request.Request(url, data=body, headers={"content-type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    cands = data.get("candidates") or []
    if not cands:
        raise RuntimeError("Empty Gemini response")
    parts = (cands[0].get("content") or {}).get("parts") or []
    return "\n".join(p.get("text", "") for p in parts).strip()


def run_prompt(prompt: str, *, timeout: int = 150) -> tuple[str, str]:
    """Run an LLM prompt using the configured backend; returns (text, backend_used)."""
    llm_cfg: dict[str, Any] = config.LLM_CFG
    backend = (os.environ.get("CKIT_LLM_BACKEND") or str(llm_cfg.get("backend") or "auto")).lower()
    model = str(llm_cfg.get("model") or "sonnet")

    if backend == "none":
        raise RuntimeError("LLM backend disabled (backend=none)")

    candidates = (
        ["claude", "agy", "anthropic_api", "gemini_api"]
        if backend == "auto"
        else [backend]
    )

    errors: list[str] = []
    for b in candidates:
        try:
            if b == "claude" and shutil.which("claude"):
                return _run_cli(["claude", "-p"], prompt, timeout), "claude-cli"
            if b == "agy" and shutil.which("agy"):
                return _run_cli(["agy", "-p"], prompt, timeout), "agy-cli"
            if b == "anthropic_api" and os.environ.get("ANTHROPIC_API_KEY"):
                return _call_anthropic_api(prompt, model, timeout), "anthropic-api"
            if b == "gemini_api" and os.environ.get("GEMINI_API_KEY"):
                return _call_gemini_api(prompt, timeout), "gemini-api"
        except Exception as exc:
            errors.append(f"{b}: {str(exc)[:120]}")

    raise RuntimeError("No working LLM backend available (" + "; ".join(errors or ["none configured"]) + ")")
