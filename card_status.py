"""Statuses picked in the dashboard (card-status.json) and clearing a card's new status."""
from __future__ import annotations

import json
import os
import re
import tempfile
import threading
from datetime import datetime, timezone
from pathlib import Path

NAME = "card-status.json"
CHOICES = {"active": "Active", "exploring": "Exploring", "parked": "Parked", "maybe-later": "Maybe later", "kill": "Dropped"}


class StatusStore:
    def __init__(self, folder: Path):
        self.path = Path(folder) / NAME
        self.lock = threading.Lock()

    def _read(self) -> dict:
        try:
            d = json.loads(self.path.read_text("utf-8"))
            return d if isinstance(d, dict) and isinstance(d.get("cards"), dict) else {"version": 1, "cards": {}}
        except (OSError, ValueError):
            return {"version": 1, "cards": {}}

    def sig(self) -> str:
        try:
            st = self.path.stat(); return f"{st.st_size}:{st.st_mtime_ns}"
        except OSError:
            return "-"

    def apply(self, cards: list[dict]) -> None:
        saved = self._read()["cards"]
        for c in cards:
            if c.get("scope") != "current":
                continue
            if "status_file" not in c:
                c["status_file"], c["status_raw_file"] = c.get("status"), c.get("status_raw")
            e = saved.get(c["id"])
            if e and e.get("status") in CHOICES:
                c["status"], c["status_raw"], c["status_set"] = e["status"], CHOICES[e["status"]], e.get("set_at")
            else:
                c["status"], c["status_raw"], c["status_set"] = c["status_file"], c["status_raw_file"], None

    def set(self, card: dict, status: str) -> None:
        if status not in CHOICES:
            raise ValueError("unknown status")
        with self.lock:
            d = self._read()
            if status == card.get("status_file"):
                d["cards"].pop(card["id"], None)
            else:
                d["cards"][card["id"]] = {"status": status, "set_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
            fd, tmp = tempfile.mkstemp(dir=self.path.parent, prefix=".status-", suffix=".tmp")
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as f:
                    json.dump(d, f, indent=1, sort_keys=True)
                os.replace(tmp, self.path)
            except BaseException:
                try:
                    os.unlink(tmp)
                except OSError:
                    pass
                raise
        self.apply([card])


NEW = "new"
LABELS = {NEW: "New", **CHOICES}
_H = re.compile(r"^(#{1,6})\s+")
_STATUS_LINE = re.compile(r"^(\s*(?:[-*]\s+)?\*\*Status:\*\*)(.*)$")
_clear_lock = threading.Lock()


def _is_new(value: str) -> bool:
    return re.match(r"^\s*new\b", value or "", re.I) is not None


def clear_new_status(path) -> bool:
    p = Path(path)
    with _clear_lock:
        data = p.read_bytes()
        bom = data[:3] if data.startswith(b"\xef\xbb\xbf") else b""
        try:
            text = data[len(bom):].decode("utf-8")
        except UnicodeDecodeError:
            return False
        out, title_seen, in_header, changed, says_new = [], False, True, False, False
        for line in text.splitlines(keepends=True):
            body = line.rstrip("\r\n\x0b\x0c\x1c\x1d\x1e\x85\u2028\u2029"); end = line[len(body):]
            h = _H.match(body)
            if in_header and h:
                if len(h.group(1)) == 1 and not title_seen:
                    title_seen = True
                elif len(h.group(1)) >= 2:
                    in_header = False
            m = _STATUS_LINE.match(body) if in_header and not h else None
            if m and m.group(2).strip():
                says_new = says_new or _is_new(m.group(2).strip())
                out.append((line, m.group(1) + end))
            else:
                out.append((line, line))
        if not says_new:
            return False
        new_text = "".join(b for _, b in out)
        st = p.stat()
        fd, tmp = tempfile.mkstemp(dir=p.parent, prefix=".status-clear-", suffix=".tmp")
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(bom + new_text.encode("utf-8"))
            os.chmod(tmp, st.st_mode & 0o7777)
            os.replace(tmp, p)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
        return True
