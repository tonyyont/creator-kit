"""Config-driven local notes, objectives, and project artifact harvester."""
from __future__ import annotations

import subprocess
from pathlib import Path

from kit import config


def harvest_real_artifacts(extra_note: str = "") -> list[dict[str, str]]:
    items: list[dict[str, str]] = []
    acfg = config.ARTIFACTS_CFG

    if extra_note.strip():
        items.append({
            "source": "user_note",
            "title": "Direct Today Note",
            "detail": extra_note.strip()[:500],
        })

    for idx, doc_path in enumerate(acfg.get("priority_docs") or [], 1):
        p = Path(str(doc_path)).expanduser()
        if p.exists() and p.is_file():
            txt = p.read_text(errors="replace")
            items.append({
                "source": f"priority:{p.name}",
                "title": p.stem,
                "detail": " ".join(txt.split())[:750],
            })

    for nd in acfg.get("notes_dirs") or []:
        nd_path = Path(str(nd)).expanduser()
        if nd_path.exists() and nd_path.is_dir():
            md_files = sorted(nd_path.rglob("*.md"), key=lambda p: p.stat().st_mtime, reverse=True)[:4]
            for p in md_files:
                txt = p.read_text(errors="replace")
                if txt.startswith("---"):
                    parts = txt.split("---", 2)
                    body = parts[2].strip() if len(parts) == 3 else txt
                else:
                    body = txt.strip()
                items.append({
                    "source": f"notes:{p.name}",
                    "title": p.stem,
                    "detail": " ".join(body.split())[:700],
                })

    obj_raw = str(acfg.get("objectives_file") or "").strip()
    if obj_raw:
        obj = Path(obj_raw).expanduser()
        if obj.exists() and obj.is_file():
            lines = [ln.strip() for ln in obj.read_text(errors="replace").splitlines() if ln.strip().startswith("#") or ln.strip().startswith("-")]
            if lines:
                items.append({
                    "source": f"objectives:{obj.name}",
                    "title": "Active Objectives",
                    "detail": " | ".join(lines[:10])[:600],
                })

    proj_raw = str(acfg.get("projects_dir") or "").strip()
    if proj_raw:
        proj_root = Path(proj_raw).expanduser()
        if proj_root.exists() and proj_root.is_dir():
            proj_dirs = [d for d in proj_root.iterdir() if d.is_dir() and not d.name.startswith(".")]
            proj_dirs.sort(key=lambda d: d.stat().st_mtime, reverse=True)
            for d in proj_dirs[:8]:
                readme = d / "README.md"
                if readme.exists():
                    snippet = " ".join(readme.read_text(errors="replace").split())[:280]
                else:
                    files = [f.name for f in sorted(d.iterdir())[:8]]
                    snippet = f"Files: {', '.join(files)}"
                items.append({
                    "source": f"project:{d.name}",
                    "title": d.name,
                    "detail": snippet,
                })
                if (d / ".git").exists():
                    try:
                        log = subprocess.check_output(["git", "-C", str(d), "log", "-n", "3", "--oneline"], text=True, timeout=5)
                        if log.strip():
                            items.append({
                                "source": f"git:{d.name}",
                                "title": f"Recent commits in {d.name}",
                                "detail": log.strip()[:300],
                            })
                    except Exception:
                        pass

    return items
