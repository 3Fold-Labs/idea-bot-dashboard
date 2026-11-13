"""Track when each current card first appeared (card-arrivals.json)."""
from __future__ import annotations

import json
import os
import tempfile
import threading
from datetime import datetime, timezone
from pathlib import Path

NAME = "card-arrivals.json"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Arrivals:
    def __init__(self, folder: Path, clock=_now):
        self.path = Path(folder) / NAME
        self.clock = clock
        self.lock = threading.Lock()
        self.data = None

    def _load(self):
        if self.data is not None:
            return
        try:
            d = json.loads(self.path.read_text("utf-8"))
            if isinstance(d, dict) and isinstance(d.get("cards"), dict):
                self.data = d
                return
        except FileNotFoundError:
            pass
        except (OSError, ValueError):
            try:
                os.replace(self.path, self.path.with_suffix(".json.bad"))
            except OSError:
                pass
        self.data = None

    def _save(self):
        try:
            fd, tmp = tempfile.mkstemp(dir=self.path.parent, prefix=".arrivals-", suffix=".tmp")
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(self.data, f, indent=1, sort_keys=True)
            os.replace(tmp, self.path)
        except OSError:
            pass

    def annotate(self, cards: list[dict]) -> None:
        cur = [c for c in cards if c.get("scope") == "current"]
        with self.lock:
            self._load()
            now, changed = self.clock(), False
            if self.data is None:
                self.data = {"version": 1, "baseline_at": now, "cards": {c["id"]: {"first_seen": now, "baseline": True} for c in cur}}
                changed = True
            known = self.data["cards"]
            for c in cur:
                if c["id"] not in known:
                    known[c["id"]] = {"first_seen": now, "new": True}
                    changed = True
            if changed:
                self._save()
            for c in cur:
                e = known[c["id"]]
                c["arrival"] = {"new": bool(e.get("new")), "first_seen": e.get("first_seen")}

    def ack(self, card_id: str) -> bool:
        with self.lock:
            self._load()
            e = (self.data or {}).get("cards", {}).get(card_id)
            if not e:
                return False
            if e.get("new"):
                e["new"] = False
                e["opened_at"] = self.clock()
                self._save()
            return True
