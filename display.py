"""Prepare card text for display."""
from __future__ import annotations

import json
import re
from pathlib import Path

FOREIGN = re.compile(r"[\u0400-\u04ff\u0590-\u05ff\u0600-\u06ff\u0900-\u097f\u0e00-\u0e7f\u3040-\u30ff"
                     r"\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af\uff66-\uff9f]")
_Q = r'(?:"([^"\n]+)"|“([^”\n]+)”|「([^」\n]+)」)'
_CAPTION = re.compile(r"^(\s*(?:[-*]\s+)?)(?:\*\*)?Caption\s*\([^)\n]*\)\s*:(?:\*\*)?\s*", re.I)
_GLOSS_AFTER = re.compile(_Q + r"\s*[.;,]?\s*(?:\(|\u2014|-|\u2013)?\s*(?:rough(?:ly)?\s+(?:english|translation)|english|translation|translated|in english|roughly)\s*:?\s*" + _Q + r"\)?", re.I)
_GLOSS_PAREN = re.compile(_Q + r"\s*\(([^()\n]+)\)")
_FCH = FOREIGN.pattern[1:-1]
_BARE_PAREN = re.compile(r"([" + _FCH + r"][" + _FCH + r"・、。ー〜！？!? ]*)\s*\(([^()\n]+)\)")
_METHOD_CLAUSE = re.compile(r"\s*(?:fetched|read|downloaded|(?:downloaded and )?described from .*|.*\bnot a full (?:motion )?watch|no audio track"
                            r"|fetched \d[\d/]*(?: [\d:]+ ?[AP]M)?(?: ET)?|\d+ when read(?: [\w/ ]+)?"
                            r"|(?:~?[\d.,]+k?\s+(?:views|impressions|likes|bookmarks|reposts|replies|quotes|copies)(?:,\s*|\s+and\s+|\s*))+when read.*)\s*", re.I)
_PAREN = re.compile(r"\s*\(([^()\n]+)\)")


def _strip_method(m):
    parts = m.group(1).split(";")
    keep = [x for x in parts if not _METHOD_CLAUSE.fullmatch(x)]
    if len(keep) == len(parts):
        return m.group(0)
    lead = m.group(0)[: len(m.group(0)) - len(m.group(0).lstrip())]
    return (lead + "(" + ";".join(keep).strip() + ")") if keep else ""


def has_foreign(s: str) -> bool:
    return bool(FOREIGN.search(s or ""))


def _q(m, start: int) -> str:
    return next(g for g in m.groups()[start:start + 3] if g is not None)


def load_translations(path: Path | None) -> dict[str, str]:
    try:
        d = json.loads(Path(path).read_text("utf-8")) if path else {}
    except (OSError, ValueError):
        return {}
    s = d.get("strings") if isinstance(d, dict) else None
    return {k: v for k, v in (s or {}).items() if isinstance(k, str) and isinstance(v, str) and k.strip() and v.strip()}


def normalize_text(text: str, tr: dict[str, str] | None = None) -> str:
    tr = tr or {}
    out = []
    for line in (text or "").split("\n"):
        line = _CAPTION.sub(r"\1Caption: ", line)

        def after(m):
            f, e = _q(m, 0), _q(m, 3)
            return f'"{e}"' if has_foreign(f) and not has_foreign(e) else m.group(0)

        def paren(m):
            f, e = _q(m, 0), m.group(4)
            return f'"{e.strip()}"' if has_foreign(f) and not has_foreign(e) else m.group(0)

        line = _GLOSS_AFTER.sub(after, line)
        line = _GLOSS_PAREN.sub(paren, line)
        line = _BARE_PAREN.sub(lambda m: m.group(2).strip() if not has_foreign(m.group(2)) else m.group(0), line)
        for k in sorted(tr, key=len, reverse=True):
            if k in line:
                line = line.replace(k, tr[k])
        line = _PAREN.sub(_strip_method, line)
        out.append(_labels(line))
    return "\n".join(out)


_LEAD = r"^(\s*(?:[-*]\s+)?)"
_LABELS = [
    (re.compile(_LEAD + r"(?:\*\*)?(?:Caption(?: only)?|Root post|Post)(?:\*\*)?\s*:(?:\*\*)?\s+", re.I), r"\1"),
    (re.compile(_LEAD + r"(?:Thread sample|Rough English)\s*:\s+", re.I), r"\1"),
    (re.compile(_LEAD + r"~?(\d+)(?:\.\d+)?s ((?:silent |vertical |split-screen )*)(video|demo|clip)\s*:\s+", re.I),
     lambda m: f"{m.group(1)}The {m.group(2)}-second {m.group(3)}{m.group(4)} shows "),
    (re.compile(r"\bQuoted ([^:\n]{1,40}?)'s own post:\s+"), r"\1's own post says: "),
    (re.compile(_LEAD + r"([A-Z][\w.]{1,30}) page:\s+titled\s+", re.I), r"\1On \2, it is titled "),
]


def _labels(line: str) -> str:
    orig = line
    for rx, rep in _LABELS:
        line = rx.sub(rep, line)
    if line != orig:
        lead = re.match(r"\s*(?:[-*]\s+)?", line).end()
        line = line[:lead] + line[lead:lead + 1].upper() + line[lead + 1:]
    return line


def untranslated(text: str) -> list[str]:
    runs = re.findall(r"[^\s\"“”「」()（）,.;:!?]*" + FOREIGN.pattern + r"[^\s\"“”「」()（）,;:!?]*", text or "")
    return list(dict.fromkeys(r.rstrip(".,;:!?。、") for r in runs if r.rstrip(".,;:!?。、")))


NEEDS_TRANSLATION = "[translation needed]"


def load_edits(path: Path | None) -> dict:
    try:
        d = json.loads(Path(path).read_text("utf-8")) if path else {}
    except (OSError, ValueError):
        return {}
    cards = d.get("cards") if isinstance(d, dict) else None
    return {k: v for k, v in (cards or {}).items() if isinstance(v, dict) and isinstance(v.get("edits"), list)}


def rekey_edits(path: Path | None, rel: str, old_sha: str, new_sha: str) -> bool:
    if not path or old_sha == new_sha:
        return False
    path = Path(path)
    try:
        d = json.loads(path.read_text("utf-8"))
    except (OSError, ValueError):
        return False
    e = (d.get("cards") or {}).get(rel) if isinstance(d, dict) else None
    if not isinstance(e, dict) or e.get("sha256") != old_sha:
        return False
    e["sha256"] = new_sha
    import os, tempfile
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".display-edits-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False, indent=1)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return True


def _apply_edits(card: dict, entry: dict) -> list[str]:
    misses = []
    for e in entry.get("edits") or []:
        if not (isinstance(e, list) and len(e) == 2 and all(isinstance(x, str) for x in e) and e[0]):
            continue
        old, new = e
        hit = False
        for s in card.get("sections") or []:
            if old in s["body"]:
                s["body"] = s["body"].replace(old, new); hit = True
        if old in card["title"]:
            card["title"] = card["title"].replace(old, new); hit = True
        if not hit:
            misses.append(old[:60])
    return misses


def load_language(path: Path | None) -> str:
    try:
        v = json.loads(Path(path).read_text("utf-8")).get("language") if path else None
    except (OSError, ValueError, AttributeError):
        v = None
    return v.strip().lower() if isinstance(v, str) and v.strip() else "en"


def normalize_card(card: dict, tr: dict[str, str] | None = None, edits: dict | None = None, lang: str = "en") -> None:
    card["title"] = normalize_text(card.get("title") or "", tr)
    for s in card.get("sections") or []:
        s["body"] = normalize_text(s.get("body") or "", tr)
        if s.get("heading"):
            s["heading"] = normalize_text(s["heading"], tr)
    entry = (edits or {}).get(card.get("rel") or "")
    card["display_edits"] = None
    if entry:
        if entry.get("sha256") == card.get("sha256"):
            misses = _apply_edits(card, entry)
            card["display_edits"] = {"state": "applied" if not misses else "partly", "missed": misses}
        else:
            card["display_edits"] = {"state": "stale", "missed": []}
    n = 0
    if not lang.startswith("en"):
        card["translation_needed"] = 0
        return
    for s in card.get("sections") or []:
        for r in untranslated(s.get("body") or ""):
            n += s["body"].count(r); s["body"] = s["body"].replace(r, NEEDS_TRANSLATION)
    for r in untranslated(card["title"]):
        n += 1; card["title"] = card["title"].replace(r, NEEDS_TRANSLATION)
    card["translation_needed"] = n
