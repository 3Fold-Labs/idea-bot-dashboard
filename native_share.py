"""Open the macOS share menu for a saved card file."""
from __future__ import annotations

import os
import re
import secrets
import shutil
import subprocess
import sys
import time
from pathlib import Path

KEEP_DAYS = 7
SRC = Path(__file__).resolve().parent / "native" / "share_helper.swift"
NAME_RE = re.compile(r"[a-z0-9][a-z0-9-]{0,120}\.html")


def outbox(app_dir: Path) -> Path:
    return Path(app_dir) / "share-outbox"


def helper_path(app_dir: Path) -> Path:
    return Path(app_dir) / "native" / "bin" / "ideas-share-helper"


def swiftc() -> str | None:
    if sys.platform != "darwin":
        return None
    p = shutil.which("swiftc") or ("/Library/Developer/CommandLineTools/usr/bin/swiftc" if Path("/Library/Developer/CommandLineTools/usr/bin/swiftc").is_file() else None)
    return p


def available(app_dir: Path) -> bool:
    if sys.platform != "darwin" or not SRC.is_file():
        return False
    h = helper_path(app_dir)
    return (h.is_file() and h.stat().st_mtime >= SRC.stat().st_mtime) or swiftc() is not None


def ensure_helper(app_dir: Path) -> Path:
    h = helper_path(app_dir)
    if h.is_file() and h.stat().st_mtime >= SRC.stat().st_mtime:
        return h
    sc = swiftc()
    if not sc:
        raise RuntimeError("The Mac share menu needs Apple's free command-line tools (xcode-select --install).")
    h.parent.mkdir(parents=True, exist_ok=True)
    tmp = h.with_name(h.name + f".build-{secrets.token_hex(4)}")
    r = subprocess.run([sc, "-O", "-o", str(tmp), str(SRC)], capture_output=True, text=True, timeout=300)
    if r.returncode != 0 or not tmp.is_file():
        tmp.unlink(missing_ok=True)
        raise RuntimeError("Couldn't build the Mac share menu helper.")
    os.chmod(tmp, 0o700)
    os.replace(tmp, h)
    return h


def prune(app_dir: Path, now: float | None = None) -> int:
    ob, n = outbox(app_dir), 0
    if not ob.is_dir():
        return 0
    cut = (now or time.time()) - KEEP_DAYS * 86400
    for d in ob.iterdir():
        if d.is_dir() and not d.is_symlink() and re.fullmatch(r"[0-9a-f]{32}", d.name) and d.stat().st_mtime < cut:
            shutil.rmtree(d, ignore_errors=True); n += 1
    return n


def save(app_dir: Path, html: str, filename: str) -> Path:
    if not NAME_RE.fullmatch(filename or ""):
        raise ValueError("bad file name")
    ob = outbox(app_dir); ob.mkdir(mode=0o700, exist_ok=True); os.chmod(ob, 0o700)
    prune(app_dir)
    d = ob / secrets.token_hex(16); d.mkdir(mode=0o700)
    p = d / filename
    fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(html.encode("utf-8")); f.flush(); os.fsync(f.fileno())
    return p


def show(app_dir: Path, path: Path) -> None:
    h = ensure_helper(app_dir)
    subprocess.Popen([str(h), str(outbox(app_dir).resolve()), str(path.resolve())], stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True, start_new_session=True)
