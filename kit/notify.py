"""Portable delivery adapters for daily cards (local, macOS iMessage, Slack, Telegram)."""
from __future__ import annotations

import json
import os
import subprocess
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from kit import config


def send_imessage(to: str, *, text: str = "", file_path: Path | None = None) -> None:
    """Send text or image attachment via macOS Messages using AppleScript."""
    if not to.strip():
        raise ValueError("imessage_to is empty in creator.yaml or --to flag")
    if file_path is not None:
        p = str(file_path.resolve()).replace('"', '\\"')
        recipient = to.replace('"', '\\"')
        script = (
            'tell application "Messages"\n'
            '  set targetService to 1st account whose service type = iMessage\n'
            f'  set targetBuddy to participant "{recipient}" of targetService\n'
            f'  send (POSIX file "{p}") to targetBuddy\n'
            'end tell\n'
        )
    elif text:
        msg = text.replace("\\", "\\\\").replace('"', '\\"')
        recipient = to.replace('"', '\\"')
        script = (
            'tell application "Messages"\n'
            '  set targetService to 1st account whose service type = iMessage\n'
            f'  set targetBuddy to participant "{recipient}" of targetService\n'
            f'  send "{msg}" to targetBuddy\n'
            'end tell\n'
        )
    else:
        raise ValueError("send_imessage requires text or file_path")

    proc = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=30)
    if proc.returncode != 0:
        raise RuntimeError(f"Messages AppleScript failed: {(proc.stderr or proc.stdout).strip()}")


def send_slack(text: str, webhook_env: str = "CKIT_SLACK_WEBHOOK") -> None:
    url = os.environ.get(webhook_env, "").strip()
    if not url:
        raise RuntimeError(f"Missing Slack webhook env var: {webhook_env}")
    body = json.dumps({"text": text}).encode("utf-8")
    req = urllib.request.Request(url, data=body, headers={"content-type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=20) as resp:
        if resp.status >= 300:
            raise RuntimeError(f"Slack webhook HTTP {resp.status}")


def send_telegram(chat_id: str, *, text: str = "", file_path: Path | None = None, token_env: str = "CKIT_TELEGRAM_TOKEN") -> None:
    token = os.environ.get(token_env, "").strip()
    if not token or not chat_id:
        raise RuntimeError(f"Missing Telegram token ({token_env}) or chat_id")
    if file_path is not None:
        proc = subprocess.run(
            [
                "curl", "-sS", "-f",
                "-F", f"chat_id={chat_id}",
                "-F", f"photo=@{file_path.resolve()}",
                f"https://api.telegram.org/bot{token}/sendPhoto",
            ],
            capture_output=True,
            text=True,
            timeout=30,
        )
        if proc.returncode != 0:
            raise RuntimeError(f"Telegram sendPhoto failed: {proc.stderr.strip()}")
    elif text:
        data = urllib.parse.urlencode({"chat_id": chat_id, "text": text}).encode("utf-8")
        req = urllib.request.Request(f"https://api.telegram.org/bot{token}/sendMessage", data=data, method="POST")
        with urllib.request.urlopen(req, timeout=20) as resp:
            if resp.status >= 300:
                raise RuntimeError(f"Telegram sendMessage HTTP {resp.status}")


def deliver_batch(
    *,
    mode: str | None = None,
    to: str = "",
    messages: list[str],
    images: list[Path],
) -> dict[str, Any]:
    """Deliver text messages & images via the configured channel (local, imessage, slack, telegram)."""
    dcfg = config.DELIVERY_CFG
    eff_mode = (mode or str(dcfg.get("mode") or "local")).lower()
    if eff_mode == "local":
        return {"sent": False, "mode": "local", "note": "Local-only mode; cards saved to disk."}

    if eff_mode == "imessage":
        target = to or str(dcfg.get("imessage_to") or "")
        for msg in messages:
            send_imessage(target, text=msg)
        for img in images:
            send_imessage(target, file_path=img)
        return {"sent": True, "mode": "imessage", "to": target, "messages": len(messages), "images": len(images)}

    if eff_mode == "telegram":
        chat_id = to or str(dcfg.get("telegram_chat_id") or "")
        token_env = str(dcfg.get("telegram_token_env") or "CKIT_TELEGRAM_TOKEN")
        for msg in messages:
            send_telegram(chat_id, text=msg, token_env=token_env)
        for img in images:
            send_telegram(chat_id, file_path=img, token_env=token_env)
        return {"sent": True, "mode": "telegram", "chat_id": chat_id, "messages": len(messages), "images": len(images)}

    if eff_mode == "slack":
        wh_env = str(dcfg.get("slack_webhook_env") or "CKIT_SLACK_WEBHOOK")
        send_slack("\n\n".join(messages), webhook_env=wh_env)
        return {"sent": True, "mode": "slack", "messages": len(messages), "images_note": f"{len(images)} local JPGs rendered"}

    raise ValueError(f"Unsupported delivery mode: {eff_mode}")
