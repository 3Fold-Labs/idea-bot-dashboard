"""Handoff queue and webhook notifier."""
from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import threading
import urllib.error
import urllib.request
import uuid
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

SCHEMA = "ideas-dashboard.handoff-request.v1"
STATE_SCHEMA = "ideas-dashboard.handoff-state.v1"
NOTIFY_SCHEMA = "ideas-dashboard.handoff-notify.v1"
REQUEST_NS = uuid.UUID("6f1d9a3e-2c47-5b8e-9a10-3fd1c0de1dea")
STATES = ("queued", "dispatching", "sent", "needs-review", "failed")
TIMEOUT_S = 8.0
UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
_lock = threading.Lock()


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def request_id_for(brief_sha256: str) -> str:
    return str(uuid.uuid5(REQUEST_NS, brief_sha256))


class ConfigStatus(dict):
    pass


def load_webhook_config(path: Path) -> tuple[dict | None, str]:
    try:
        st = path.lstat()
    except FileNotFoundError:
        return None, "Connection setup needed"
    except OSError:
        return None, "Connection setup needed (config unreadable)"
    if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode):
        return None, "Connection setup needed (config must be a regular file)"
    if st.st_mode & 0o077:
        return None, "Connection setup needed (config permissions must be 600)"
    if hasattr(os, "getuid") and st.st_uid != os.getuid():
        return None, "Connection setup needed (config owned by another user)"
    try:
        data = json.loads(path.read_text("utf-8"))
    except (OSError, ValueError):
        return None, "Connection setup needed (config is not valid JSON)"
    err = validate_config(data)
    if err:
        return None, f"Connection setup needed ({err})"
    return {"url": data["url"], "key": data["key"]}, "Connected"


def validate_config(data) -> str | None:
    if not isinstance(data, dict):
        return "config must be an object"
    url, key = data.get("url"), data.get("key")
    if not isinstance(url, str) or not isinstance(key, str):
        return "url and key required"
    u = urlsplit(url.strip())
    if u.scheme != "https" or not u.hostname or u.username or u.password or u.query or u.fragment:
        return "url must be https with no credentials, query, or fragment"
    if not re.fullmatch(r"/automations/webhook/[A-Za-z0-9_-]+", u.path or ""):
        return "url must be an /automations/webhook/<id> URL"
    if not key or len(key) < 16 or any(c.isspace() for c in key):
        return "key looks invalid"
    return None


def notify_webhook(cfg: dict, payload: dict, timeout: float | None = None) -> dict:
    body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    req = urllib.request.Request(cfg["url"], data=body, method="POST", headers={
        "Content-Type": "application/json",
        "Authorization": f"Bearer {cfg['key']}",
        "X-Automation-Key": cfg["key"],
        "User-Agent": "IdeasDashboard/0.1.1",
    })
    try:
        with urllib.request.urlopen(req, timeout=timeout or TIMEOUT_S) as r:
            code = r.status
    except urllib.error.HTTPError as e:
        code = e.code
    except Exception as e:
        return {"http_status": None, "ok": False, "error": type(e).__name__}
    return {"http_status": code, "ok": code == 200, "error": None if code == 200 else f"HTTP {code}"}


class Queue:
    def __init__(self, directory: Path, config_path: Path, notifier=notify_webhook):
        self.dir = directory
        self.config_path = config_path
        self.notifier = notifier

    def connection(self) -> dict:
        cfg, reason = load_webhook_config(self.config_path)
        return {"configured": cfg is not None, "label": reason}

    def _path(self, rid: str, suffix: str = "") -> Path:
        if not UUID_RE.match(rid):
            raise ValueError("bad request id")
        return self.dir / f"{rid}{suffix}.json"

    def submit(self, *, recipient: dict, card: dict, task: str, avoid: list, done_when: str,
               brief: str, brief_sha256: str) -> tuple[int, dict]:
        cfg, reason = load_webhook_config(self.config_path)
        if cfg is None:
            return 503, {"status": "connection_setup_needed", "message": reason, "sent": False}
        rid = request_id_for(brief_sha256)
        record = {
            "schema": SCHEMA,
            "request_id": rid,
            "recipient": {"id": recipient["id"], "name": recipient["name"]},
            "card": {"path": card["abs"], "id": card["id"], "title": card["title"], "file_sha256": card["sha256"]},
            "task": task,
            "avoid": avoid,
            "done_when": done_when,
            "brief": brief,
            "brief_sha256": brief_sha256,
            "confirmed": True,
            "confirmed_via": "Ideas Dashboard explicit confirmation checkbox",
            "state": "queued",
            "created_at": now_iso(),
        }
        with _lock:
            self.dir.mkdir(mode=0o700, exist_ok=True)
            path = self._path(rid)
            try:
                fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            except FileExistsError:
                existing = self.read(rid)
                if existing.get("brief_sha256") not in (None, brief_sha256):
                    return 409, {"status": "conflict", "request_id": rid, "sent": False}
                existing["created"] = False
                return 200, existing
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(record, f, ensure_ascii=False, indent=2)
                f.flush()
                os.fsync(f.fileno())
            os.chmod(path, 0o400)
            outcome = self.notifier(cfg, {"action": "dispatch_confirmed_idea", "request_id": rid})
            note = {
                "schema": NOTIFY_SCHEMA, "request_id": rid, "attempted_at": now_iso(),
                "http_status": outcome.get("http_status"),
                "outcome": "awaiting_bot_dispatch" if outcome.get("ok") else "notify_failed",
                "error": outcome.get("error"),
            }
            try:
                nfd = os.open(self._path(rid, ".notify"), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                with os.fdopen(nfd, "w", encoding="utf-8") as f:
                    json.dump(note, f, indent=2)
            except FileExistsError:
                pass
        res = self.read(rid)
        res["created"] = True
        return 200, res

    def read(self, rid: str) -> dict:
        path = self._path(rid)
        if not path.exists():
            return {"request_id": rid, "exists": False, "state": None, "sent": False}
        try:
            rec = json.loads(path.read_text("utf-8"))
        except (OSError, ValueError):
            return {"request_id": rid, "exists": True, "state": "saving", "sent": False}
        out = {"request_id": rid, "exists": True, "recipient": rec.get("recipient"), "card_id": rec.get("card", {}).get("id"),
               "brief_sha256": rec.get("brief_sha256"), "created_at": rec.get("created_at"), "state": "queued", "state_note": None}
        npath = self._path(rid, ".notify")
        if npath.exists():
            try:
                n = json.loads(npath.read_text("utf-8"))
                out["notification"] = {k: n.get(k) for k in ("attempted_at", "http_status", "outcome", "error")}
            except (OSError, ValueError):
                out["notification"] = {"outcome": "unreadable"}
        else:
            out["notification"] = None
        spath = self._path(rid, ".state")
        if spath.exists():
            try:
                s = json.loads(spath.read_text("utf-8"))
                st = s.get("state")
                if s.get("request_id") != rid or st not in STATES:
                    out["state"], out["state_note"] = "needs-review", "state file invalid"
                else:
                    out["state"] = st
                    out["state_note"] = str(s.get("note", ""))[:300] or None
                    out["state_updated_at"] = s.get("updated_at")
            except (OSError, ValueError):
                out["state"], out["state_note"] = "needs-review", "state file unreadable"
        out["sent"] = out["state"] == "sent"
        return out

    def list(self, limit: int = 50) -> list[dict]:
        if not self.dir.is_dir():
            return []
        ids = sorted((p.stem for p in self.dir.glob("*.json") if UUID_RE.match(p.stem)),
                     key=lambda r: self._path(r).stat().st_mtime, reverse=True)
        return [self.read(r) for r in ids[:limit]]
