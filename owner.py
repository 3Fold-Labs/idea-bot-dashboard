#!/usr/bin/env python3
"""Owner settings (owner.json) and ideas folder location."""
from __future__ import annotations

import json
import os
import re
import tempfile
from pathlib import Path

OWNER_FILE = "owner.json"
EXAMPLE_FILE = "owner.example.json"
DEFAULT_REL_ROOT = "ideas"
DEFAULT_CURRENT = "current"

GENERIC = {
    "display_name": "the owner",
    "short_name": "Owner",
    "possessive": "the owner's",
}


def split_name(display_name: str) -> tuple[str, str]:
    name = " ".join((display_name or "").split())
    if not name:
        return GENERIC["short_name"], GENERIC["possessive"]
    short = name.split()[0]
    poss = short + "'" if short.endswith("s") else short + "'s"
    return short, poss


def _clean_dirname(name: str | None, default: str, allow_empty: bool = False) -> str:
    n = (name or "").strip().replace("\\", "/").strip("/")
    if not n:
        return "" if allow_empty else default
    if n in (".", "..") or "/" in n:
        return "" if allow_empty else default
    if any(ch in n for ch in '<>:"|?*'):
        return "" if allow_empty else default
    return n


def make_owner(
    display_name: str,
    short_name: str | None = None,
    possessive: str | None = None,
    ideas_root: str = DEFAULT_REL_ROOT,
    current_dirname: str = DEFAULT_CURRENT,
) -> dict:
    display = " ".join((display_name or "").split())
    if not display:
        raise ValueError("display_name is required")
    short, poss = split_name(display)
    if short_name and short_name.strip():
        short = short_name.strip()
        poss = short + "'" if short.endswith("s") else short + "'s"
    if possessive and possessive.strip():
        poss = possessive.strip()
    if current_dirname is None:
        cur = DEFAULT_CURRENT
    else:
        cur = _clean_dirname(current_dirname, DEFAULT_CURRENT, allow_empty=True)
    return {
        "display_name": display,
        "short_name": short,
        "possessive": poss,
        "ideas_root": ideas_root,
        "current_dirname": cur,
        "configured": True,
    }


def load_owner(app_dir: Path, path: Path | None = None) -> dict:
    p = Path(path) if path is not None else Path(app_dir) / OWNER_FILE
    if not p.is_file():
        return {**GENERIC, "ideas_root": None, "current_dirname": None, "legacy_dirnames": [], "configured": False, "path": str(p)}
    try:
        data = json.loads(p.read_text("utf-8"))
    except (OSError, ValueError):
        return {**GENERIC, "ideas_root": None, "current_dirname": None, "legacy_dirnames": [], "configured": False, "path": str(p)}
    if not isinstance(data, dict):
        return {**GENERIC, "ideas_root": None, "current_dirname": None, "legacy_dirnames": [], "configured": False, "path": str(p)}
    display = " ".join(str(data.get("display_name") or "").split())
    if not display:
        return {**GENERIC, "ideas_root": data.get("ideas_root"), "current_dirname": data.get("current_dirname"),
                "legacy_dirnames": clean_legacy_dirnames(data.get("legacy_dirnames")),
                "configured": False, "path": str(p)}
    short, poss = split_name(display)
    short = str(data.get("short_name") or short).strip() or short
    poss = str(data.get("possessive") or poss).strip() or poss
    pats = data.get("blocked_bot_patterns")
    result = {
        "display_name": display,
        "short_name": short,
        "possessive": poss,
        "ideas_root": data.get("ideas_root"),
        "current_dirname": data.get("current_dirname"),
        "legacy_dirnames": clean_legacy_dirnames(data.get("legacy_dirnames")),
        "configured": True,
        "path": str(p),
    }
    if isinstance(pats, list):
        result["blocked_bot_patterns"] = [x for x in pats if isinstance(x, str)]
    return result


def save_owner(app_dir: Path, owner: dict) -> Path:
    app_dir = Path(app_dir)
    path = app_dir / OWNER_FILE
    body = {
        "display_name": owner["display_name"],
        "short_name": owner["short_name"],
        "possessive": owner["possessive"],
        "ideas_root": owner.get("ideas_root") or DEFAULT_REL_ROOT,
        "current_dirname": owner["current_dirname"] if "current_dirname" in owner and owner["current_dirname"] is not None else DEFAULT_CURRENT,
    }
    if "legacy_dirnames" in owner:
        body["legacy_dirnames"] = clean_legacy_dirnames(owner.get("legacy_dirnames"))
    pats = owner.get("blocked_bot_patterns")
    if isinstance(pats, list):
        body["blocked_bot_patterns"] = [x for x in pats if isinstance(x, str)]
    raw = json.dumps(body, indent=2, ensure_ascii=False) + "\n"
    fd, tmp = tempfile.mkstemp(prefix=".owner.", suffix=".tmp", dir=str(app_dir))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(raw)
        os.replace(tmp, path)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return path


def resolve_current_dirname(root: Path, configured: str | None = None) -> str:
    if configured is None:
        return DEFAULT_CURRENT
    return _clean_dirname(str(configured), DEFAULT_CURRENT, allow_empty=True)


def cards_path(root: Path, current_dirname: str | None) -> Path:
    name = resolve_current_dirname(root, current_dirname)
    root = Path(root)
    return root if name == "" else root / name


def clean_legacy_dirnames(names) -> list[str]:
    if not isinstance(names, list):
        return []
    out: list[str] = []
    seen: set[str] = set()
    for raw in names:
        if not isinstance(raw, str):
            continue
        n = _clean_dirname(raw, "", allow_empty=True)
        if not n or n in seen:
            continue
        seen.add(n)
        out.append(n)
    return out


def legacy_paths(root: Path, names: list[str] | None) -> list[Path]:
    root = Path(root)
    out: list[Path] = []
    for n in clean_legacy_dirnames(names):
        d = root / n
        if d.is_dir():
            out.append(d)
    return out


def resolve_ideas_root(app_dir: Path, owner: dict | None = None) -> Path:
    app_dir = Path(app_dir).resolve()
    owner = owner if owner is not None else load_owner(app_dir)
    raw = owner.get("ideas_root")
    if raw:
        p = Path(str(raw))
        return (p if p.is_absolute() else (app_dir / p)).resolve()
    return (app_dir / DEFAULT_REL_ROOT).resolve()


def public_owner(owner: dict) -> dict:
    return {
        "display_name": owner.get("display_name") or GENERIC["display_name"],
        "short_name": owner.get("short_name") or GENERIC["short_name"],
        "possessive": owner.get("possessive") or GENERIC["possessive"],
        "configured": bool(owner.get("configured")),
    }


def default_avoid(owner: dict) -> list[str]:
    short = owner.get("short_name") or GENERIC["short_name"]
    poss = owner.get("possessive") or GENERIC["possessive"]
    return [
        "Treat the idea card and its attachments as read-only: do not edit, move, rename, or delete them.",
        "Do not rescore the idea or change its status.",
        f"Ask {short} before spending money, deleting anything, sending external messages, posting publicly, or going live.",
        f"Do not copy private card content to public repos, cloud pages, or third-party services without {poss} explicit yes.",
    ]


def default_done(owner: dict) -> str:
    short = owner.get("short_name") or GENERIC["short_name"]
    return f"Report back to {short} with what you did, evidence (file paths or links), and open questions. Stop when the requested task is complete."


def bootstrap(
    app_dir: Path,
    display_name: str,
    short_name: str | None = None,
    possessive: str | None = None,
    ideas_root: str | None = None,
    current_dirname: str | None = None,
    migrate_existing: bool = False,
) -> dict:
    app_dir = Path(app_dir).resolve()
    app_dir.mkdir(parents=True, exist_ok=True)
    if migrate_existing:
        if ideas_root is None:
            raise FileNotFoundError(
                "Pass --ideas-root to adopt an existing store, or omit --migrate-existing to create a new empty one."
            )
        rel_root = ideas_root
        cur = "" if current_dirname is None else current_dirname
    else:
        rel_root = ideas_root if ideas_root is not None else DEFAULT_REL_ROOT
        cur = current_dirname if current_dirname is not None else DEFAULT_CURRENT
    owner = make_owner(display_name, short_name, possessive, rel_root, cur)
    if (app_dir / OWNER_FILE).is_file():
        prev = load_owner(app_dir)
        if prev.get("configured") and isinstance(prev.get("blocked_bot_patterns"), list):
            owner["blocked_bot_patterns"] = prev["blocked_bot_patterns"]
        if prev.get("configured") and prev.get("legacy_dirnames"):
            owner["legacy_dirnames"] = prev["legacy_dirnames"]
    save_owner(app_dir, owner)
    owner = load_owner(app_dir)
    root = resolve_ideas_root(app_dir, owner)
    current = cards_path(root, owner.get("current_dirname"))
    if migrate_existing:
        for sub in ("logs", "covers", "handoffs"):
            (app_dir / sub).mkdir(exist_ok=True)
        bots = app_dir / "bots.json"
        if not bots.exists() and (app_dir / "bots.example.json").exists():
            bots.write_text((app_dir / "bots.example.json").read_text("utf-8"), "utf-8")
        return owner
    current.mkdir(parents=True, exist_ok=True)
    (current / "Inbox").mkdir(exist_ok=True)
    for sub in ("logs", "covers", "handoffs"):
        (app_dir / sub).mkdir(exist_ok=True)
    bots = app_dir / "bots.json"
    example = app_dir / "bots.example.json"
    if not bots.exists() and example.exists():
        bots.write_text(example.read_text("utf-8"), "utf-8")
    readme = current / "README.md"
    if not readme.exists():
        readme.write_text(
            "# Ideas\n\nSave one markdown file per idea in this folder or a category subfolder "
            "(for example Inbox). Then start the dashboard and use Refresh from files.\n",
            "utf-8",
        )
    return owner
