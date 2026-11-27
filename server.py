#!/usr/bin/env python3
"""Ideas Dashboard: a local web viewer for idea cards."""
from __future__ import annotations

import display
import argparse
import hashlib
import html
import json
import mimetypes
import os
import re
import secrets
import socket
import sys
import threading
import time
import unicodedata
import urllib.parse
import uuid

import handoff as hq
from datetime import datetime, timezone
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse, unquote, parse_qs

import localpaths
import owner as ow

APP_DIR = Path(__file__).resolve().parent
STATIC_DIR = APP_DIR / "static"
CURRENT_DIRNAME = ow.DEFAULT_CURRENT
IGNORED_FILES = {".DS_Store", "Thumbs.db", ".localized"}
IMAGE_EXT = {".jpg", ".jpeg", ".png", ".gif", ".webp"}
VIDEO_EXT = {".mp4", ".mov", ".m4v", ".webm"}
TEXT_EXT = {".txt", ".csv", ".md", ".json", ".mjs", ".js", ".log"}
INLINE_TYPES = {
    ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".gif": "image/gif",
    ".webp": "image/webp", ".mp4": "video/mp4", ".m4v": "video/mp4", ".mov": "video/quicktime",
    ".webm": "video/webm", ".pdf": "application/pdf",
}
KNOWN_STATUSES = ("new", "active", "parked", "exploring", "maybe-later", "kill")
MAX_POST = 256 * 1024
SENDING_ENABLED = False
FILE_PATH_EXT = r"(?:md|txt|csv|pdf|jpe?g|png|gif|webp|html?|mp4|mov|json|mjs|js)"


def _id(rel: str) -> str:
    return hashlib.sha1(rel.encode("utf-8")).hexdigest()[:12]


def read_text(p: Path) -> tuple[str, list[str]]:
    data = p.read_bytes()
    warnings = []
    if data.startswith(b"\xef\xbb\xbf"):
        data = data[3:]
        warnings.append("utf8-bom-stripped-for-display")
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        text = data.decode("utf-8", errors="replace")
        warnings.append("invalid-utf8-replaced")
    return text, warnings


META_RE = re.compile(r"^\s*(?:[-*]\s+)?\*\*([^*:\n]{1,40}):\*\*\s*(.*?)\s*$")
H_RE = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
URL_RE = re.compile(r"https?://[^\s<>()\[\]\"'`]+")
SCORE_H_RE = re.compile(r"^Score\s*:?\s*(\d+(?:\.\d+)?)\s*/\s*(\d+)\b(.*)$", re.I)
SCORE_LINE_RE = re.compile(r"^\s*[-*]\s*\**(Fit|Timing|Effort|Upside)\**\s+(\d+(?:\.\d+)?)\s*(\(([^)]*)\))?\s*[:\-\u2013\u2014]?\s*(.*)$", re.I)
DATE_META_RE = re.compile(r"(\d{1,2})/(\d{1,2})/(\d{2,4})")
DATE_FILE_RE = re.compile(r"^(\d{2})-(\d{2})-(\d{2}|\d{4})-(.+)$")


def clean_url(u: str) -> str:
    return u.rstrip(".,;:!?*_")


def norm_url(u: str) -> str:
    u = clean_url(u).lower()
    u = re.sub(r"^https?://(www\.)?", "", u)
    u = u.split("?")[0].split("#")[0].rstrip("/")
    return u


def norm_text(s: str) -> str:
    s = unicodedata.normalize("NFKD", s)
    s = "".join(c for c in s if not unicodedata.combining(c))
    return s.casefold()


def parse_date_meta(value: str) -> str | None:
    m = DATE_META_RE.search(value or "")
    if not m:
        return None
    mo, d, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
    if y < 100:
        y += 2000
    try:
        return datetime(y, mo, d).strftime("%Y-%m-%d")
    except ValueError:
        return None


def parse_date_file(stem: str) -> tuple[str | None, str]:
    m = DATE_FILE_RE.match(stem)
    if not m:
        return None, stem
    mo, d, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
    if y < 100:
        y += 2000
    try:
        return datetime(y, mo, d).strftime("%Y-%m-%d"), m.group(4)
    except ValueError:
        return None, m.group(4)


def parse_markdown(text: str) -> dict:
    lines = text.splitlines()
    title = None
    meta: dict[str, str] = {}
    meta_order = []
    sections = []
    cur = {"heading": None, "level": 0, "lines": []}
    seen_h2 = False
    for line in lines:
        hm = H_RE.match(line)
        if hm and title is None and len(hm.group(1)) == 1:
            title = hm.group(2)
            continue
        if hm and len(hm.group(1)) >= 2:
            if cur["heading"] is not None or any(l.strip() for l in cur["lines"]):
                sections.append(cur)
            cur = {"heading": hm.group(2), "level": len(hm.group(1)), "lines": []}
            seen_h2 = True
            continue
        if not seen_h2:
            mm = META_RE.match(line)
            if mm:
                k = mm.group(1).strip()
                if k not in meta:
                    meta_order.append(k)
                    meta[k] = mm.group(2)
                else:
                    meta[k] += " | " + mm.group(2)
                continue
        cur["lines"].append(line)
    sections.append(cur)
    out_sections = []
    for s in sections:
        body = "\n".join(s["lines"]).strip("\n")
        if s["heading"] is None and not body.strip():
            continue
        out_sections.append({"heading": s["heading"], "level": s["level"], "body": body})
    return {"title": title, "meta": meta, "meta_order": meta_order, "sections": out_sections}


def parse_score(sections: list[dict]) -> dict | None:
    for s in sections:
        h = s["heading"] or ""
        m = SCORE_H_RE.match(h)
        if not m and not h.lower().startswith("score"):
            continue
        comps = []
        for line in s["body"].splitlines():
            cm = SCORE_LINE_RE.match(line)
            if cm:
                note = cm.group(4) or ""
                comps.append({
                    "name": cm.group(1).capitalize(), "value": float(cm.group(2)),
                    "annotation": note, "reason": cm.group(5),
                    "low_confidence": "low-confidence" in line.lower() or "low confidence" in line.lower(),
                    "override": "override" in line.lower(),
                })
        total = float(m.group(1)) if m else None
        mx = float(m.group(2)) if m else None
        return {
            "heading": h, "total": total, "max": mx, "components": comps,
            "low_confidence": any(c["low_confidence"] for c in comps) or "low-confidence" in s["body"].lower(),
            "override": "override" in (h + s["body"]).lower(),
        }
    return None


def split_tags(raw: str) -> tuple[list[str], dict[str, str]]:
    if not raw:
        return [], {}
    parts = [p.strip() for p in re.split(r"\s+·\s+|\s*;\s*|\s*\|\s*", raw) if p.strip()]
    facets = {}
    for p in parts:
        if ":" in p:
            k, v = p.split(":", 1)
            if 0 < len(k.strip()) <= 20:
                facets[k.strip().lower()] = v.strip()
    return parts, facets


def find_root_paths(text: str, root: Path) -> list[Path]:
    found = []
    rs = str(root)
    for line in text.splitlines():
        start = 0
        while True:
            i = line.find(rs, start)
            if i < 0:
                break
            rest = line[i:]
            cand = rest
            hit = None
            for _ in range(400):
                c = cand.rstrip(" .,;:)]>*`'\"")
                if c != rs and Path(c).exists():
                    hit = Path(c)
                    break
                cut = max(cand.rfind(" "), cand.rfind("("), cand.rfind(";"), cand.rfind(","), cand.rfind(")"))
                if cut <= len(rs):
                    break
                cand = cand[:cut]
            if hit is not None:
                found.append(hit)
            start = i + len(rs)
    return found


EXCERPT_SECTIONS = ("source gist", "my angle", "owner's angle", "angle", "summary", "idea", "opportunity")


def plain(md: str) -> str:
    t = re.sub(r"```.*?```", " ", md, flags=re.S)
    t = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", t)
    t = URL_RE.sub("", t)
    t = localpaths.strip_local_paths(t)
    t = re.sub(r"^\s*(?:[-*+]|\d+[.)])\s+", "", t, flags=re.M)
    t = re.sub(r"[*`#>]+", "", t)
    t = re.sub(r"(?<![\w@])_+|_+(?!\w)", "", t)
    return re.sub(r"\s+", " ", t).strip()


_SENT_SPLIT = re.compile(r'(?:(?<=[.!?])|(?<=[.!?]["”)]))\s+(?=["“(]?[A-Z0-9@])')


def make_excerpt(sections: list[dict], limit: int = 320) -> str:
    pick = None
    for want in EXCERPT_SECTIONS:
        for s_ in sections:
            if (s_["heading"] or "").strip().lower().startswith(want) and plain(s_["body"]):
                pick = s_["body"]
                break
        if pick:
            break
    if pick is None:
        pick = next((s_["body"] for s_ in sections if plain(s_["body"]) and not (s_["heading"] or "").lower().startswith(("score", "source url", "related", "original", "supporting"))), "")
    t = plain(pick)
    t = re.sub(r"^((?:[\w.]+(?:'s|s') idea)|(?:the owner's idea)|From the original card[^:]*):\s*", "", t, flags=re.I)
    sents = [x for x in _SENT_SPLIT.split(t) if x]
    if sents and re.fullmatch(r'["“][^"“”]+[.!?]["”]', sents[0]):
        sents[0] = sents[0][1:-1]
    out = ""
    for x in sents:
        if out and len(out) + 1 + len(x) > limit:
            break
        out = f"{out} {x}" if out else x
        if len(out) >= limit * 0.6:
            break
    return out


LIVE_COVER_KINDS = ("saved-image", "video-frame", "source-media", "generated")


def source_link(c) -> str | None:
    for u in c.get("source_urls") or []:
        try:
            p = urllib.parse.urlsplit(u)
        except ValueError:
            continue
        if p.scheme in ("http", "https") and p.hostname:
            return u
    return None


def prettyhost(u: str) -> str:
    try:
        return (urllib.parse.urlsplit(u).hostname or "").removeprefix("www.")
    except ValueError:
        return ""


def cover_key(rel: str) -> str:
    return hashlib.sha1(("cover:" + rel).encode()).hexdigest()[:16]


class Index:
    def __init__(self, root: Path, covers_dir: Path | None = None, current_dirname: str | None = None,
                 legacy_dirnames: list[str] | None = None):
        self.covers_dir = (covers_dir or (APP_DIR / "covers")).resolve()
        self.cover_files: dict[str, Path] = {}
        self.root = root.resolve()
        self.root_aliases = list(dict.fromkeys([str(self.root), str(root.absolute())]))
        self.current_dirname = ow.resolve_current_dirname(self.root, current_dirname)
        self.current = ow.cards_path(self.root, self.current_dirname)
        self.legacy_dirnames = ow.clean_legacy_dirnames(legacy_dirnames)
        self.assets: dict[str, Path] = {}
        self.cards: dict[str, dict] = {}

    def _asset(self, p: Path) -> dict:
        rp = p.resolve()
        rel = rp.relative_to(self.root).as_posix()
        aid = _id("asset:" + rel)
        self.assets[aid] = rp
        ext = rp.suffix.lower()
        kind = "image" if ext in IMAGE_EXT else "video" if ext in VIDEO_EXT else "pdf" if ext == ".pdf" else \
            "html" if ext in (".html", ".htm") else "text" if ext in TEXT_EXT else "other"
        st = rp.stat()
        return {"id": aid, "name": rp.name, "rel": rel, "abs": str(rp), "ext": ext, "kind": kind,
                "size": st.st_size, "url": f"/api/asset/{aid}/{_safe_name(rp.name)}"}

    def _card(self, p: Path, scope: str) -> dict:
        text, warns = read_text(p)
        rel = p.relative_to(self.root).as_posix()
        parsed = parse_markdown(text)
        meta = parsed["meta"]
        stem = p.stem
        file_date, slug = parse_date_file(stem)
        date_iso = parse_date_meta(meta.get("Date", "")) or file_date
        status_raw = meta.get("Status", "")
        status = None
        for s in KNOWN_STATUSES:
            if re.match(rf"^\s*{re.escape(s)}\b", status_raw, re.I):
                status = s
                break
        if status is None and status_raw:
            status = status_raw.split()[0].strip("(),").lower()
        category = (meta.get("Category") or "").strip().lower() or None
        folder = p.parent.relative_to(self.root).as_posix()
        if scope == "current" and not category:
            category = p.parent.name
        tags, facets = split_tags(meta.get("Tags", ""))
        score = parse_score(parsed["sections"])
        urls = []
        for u in URL_RE.findall(text):
            u = clean_url(u)
            if u not in urls:
                urls.append(u)
        source_urls = []
        for s in parsed["sections"]:
            if (s["heading"] or "").lower().startswith("source url") or (s["heading"] or "").lower() == "source":
                source_urls += [clean_url(u) for u in URL_RE.findall(s["body"])]
        for k, v in meta.items():
            if k.lower().startswith("source"):
                source_urls += [clean_url(u) for u in URL_RE.findall(v)]
        source_urls = list(dict.fromkeys(source_urls))
        st = p.stat()
        cid = _id(rel)
        card = {
            "id": cid, "scope": scope, "rel": rel, "abs": str(p), "folder": folder, "filename": p.name,
            "slug": slug, "title": parsed["title"] or stem, "has_h1": parsed["title"] is not None,
            "meta": meta, "meta_order": parsed["meta_order"], "date": date_iso, "date_raw": meta.get("Date"),
            "status": status, "status_raw": status_raw or None, "category": category,
            "tags": tags, "tag_facets": facets, "score": score, "sections": parsed["sections"],
            "urls": urls, "source_urls": source_urls, "raw": text, "warnings": warns,
            "sha256": hashlib.sha256(p.read_bytes()).hexdigest(), "bytes": st.st_size,
            "mtime": datetime.fromtimestamp(st.st_mtime, timezone.utc).isoformat(),
            "assets": [], "linked_paths": [], "related": [], "original_paths": [],
            "legacy_links": [], "duplicate_of": [], "legacy_class": None,
        }
        return card

    def build(self) -> dict:
        t0 = time.time()
        self.assets.clear()
        self.cards.clear()
        recon = []
        current_cards = []
        if self.current.is_dir():
            for p in sorted(self.current.rglob("*")):
                if p.is_symlink():
                    recon.append({"rel": p.relative_to(self.root).as_posix(), "class": "excluded-symlink"})
                    continue
                if not p.is_file():
                    continue
                rel = p.relative_to(self.root).as_posix()
                inside_files = any(part.endswith("-files") for part in p.relative_to(self.current).parts[:-1])
                if p.name in IGNORED_FILES:
                    recon.append({"rel": rel, "class": "excluded-system-file"})
                elif inside_files:
                    recon.append({"rel": rel, "class": "current-attachment" if p.suffix.lower() != ".md" else "current-attachment-helper-md"})
                elif p.suffix.lower() == ".md" and p.name.lower().startswith("readme"):
                    recon.append({"rel": rel, "class": "excluded-readme"})
                elif p.suffix.lower() == ".md":
                    c = self._card(p, "current")
                    current_cards.append(c)
                    recon.append({"rel": rel, "class": "current-card", "card_id": c["id"]})
                else:
                    recon.append({"rel": rel, "class": "current-loose-file"})
        by_abs = {}
        for c in current_cards:
            p = Path(c["abs"])
            fdir = p.with_name(p.stem + "-files")
            if fdir.is_dir():
                for a in sorted(fdir.rglob("*")):
                    if a.is_file() and not a.is_symlink() and a.name not in IGNORED_FILES:
                        c["assets"].append(self._asset(a))
            self.cards[c["id"]] = c
            by_abs[str(p.resolve())] = c
        legacy_dirs = ow.legacy_paths(self.root, self.legacy_dirnames)
        legacy_md, legacy_other = [], []
        for d in legacy_dirs:
            for p in sorted(d.rglob("*")):
                if p.is_symlink():
                    recon.append({"rel": p.relative_to(self.root).as_posix(), "class": "excluded-symlink"})
                    continue
                if not p.is_file():
                    continue
                if p.name in IGNORED_FILES:
                    recon.append({"rel": p.relative_to(self.root).as_posix(), "class": "excluded-system-file"})
                elif p.suffix.lower() == ".md":
                    legacy_md.append(p)
                else:
                    legacy_other.append(p)
        referenced: dict[str, list[tuple[str, str]]] = {}
        for c in current_cards:
            cdir = Path(c["abs"]).parent
            for s in c["sections"]:
                h = (s["heading"] or "").lower()
                kind = "original" if h.startswith("original") else "related" if h.startswith("related") else "mention"
                hits = []
                for alias in self.root_aliases:
                    hits += find_root_paths(s["body"], Path(alias))
                for rp in dict.fromkeys(h.resolve() for h in hits):
                    rp = rp.resolve()
                    referenced.setdefault(str(rp), []).append((c["id"], kind))
                    c["linked_paths"].append({"abs": str(rp), "kind": kind, "is_dir": rp.is_dir()})
                    if kind == "original":
                        c["original_paths"].append(str(rp))
                if kind == "related":
                    for line in s["body"].splitlines():
                        t = line.strip().lstrip("-*").strip()
                        if t:
                            c["related"].append({"text": t, "target_id": None})
            own = {a["abs"] for a in c["assets"]}
            for lp in c["linked_paths"]:
                p = Path(lp["abs"])
                if lp["kind"] == "related" or p.suffix.lower() == ".md" and str(p) in by_abs:
                    continue
                files = [p] if p.is_file() else sorted(x for x in p.rglob("*") if x.is_file() and not x.is_symlink()) if p.is_dir() else []
                for f in files:
                    if f.name in IGNORED_FILES or str(f.resolve()) in own:
                        continue
                    a = self._asset(f)
                    a["linked"] = True
                    a["link_kind"] = lp["kind"]
                    c["assets"].append(a)
                    own.add(a["abs"])
        cur_att = {}
        for c in current_cards:
            for a in c["assets"]:
                if not a.get("linked"):
                    cur_att.setdefault((a["name"], a["size"]), c["id"])
        cur_by_slug = {c["slug"]: c for c in current_cards}
        cur_by_url = {}
        for c in current_cards:
            for u in c["urls"]:
                cur_by_url.setdefault(norm_url(u), set()).add(c["id"])
        legacy_cards = []
        for p in legacy_md:
            rel = p.relative_to(self.root).as_posix()
            rp = str(p.resolve())
            c = self._card(p, "legacy")
            refs = referenced.get(rp, [])
            orig_ids = sorted({cid for cid, k in refs if k == "original"})
            other_ids = sorted({cid for cid, k in refs if k != "original"})
            in_outputs = "outputs" in p.relative_to(self.root).parts
            att_match = cur_att.get((p.name, p.stat().st_size))
            cls, targets, reason = None, [], ""
            if orig_ids:
                cls, targets, reason = "legacy-original-absorbed", orig_ids, "listed under 'Original card' in current card"
            elif in_outputs:
                cls, reason = "legacy-support-copy", "generated output copy folder"
                targets = [att_match] if att_match else []
            elif att_match:
                cls, targets, reason = "legacy-support-copy", [att_match], "same filename and size as a current attachment"
            elif other_ids:
                cls, targets, reason = "legacy-support-referenced", other_ids, "referenced as supporting file by current card"
            elif c["slug"] in cur_by_slug:
                cls, targets, reason = "legacy-migrated-duplicate", [cur_by_slug[c["slug"]]["id"]], "same slug as current card"
            else:
                hits = set()
                for u in c["urls"]:
                    hits |= cur_by_url.get(norm_url(u), set())
                if hits:
                    cls, targets, reason = "legacy-probable-duplicate", sorted(hits), "shares a source URL with current card(s)"
                elif not c["has_h1"]:
                    cls, reason = "legacy-support-doc", "no H1 title; treated as support document"
                else:
                    cls, reason = "legacy-unique-idea", "no current card links, slug, attachment or source URL match"
            c["legacy_class"], c["duplicate_of"], c["legacy_reason"] = cls, targets, reason
            recon.append({"rel": rel, "class": cls, "card_id": c["id"], "targets": targets, "reason": reason})
            is_idea = cls in ("legacy-original-absorbed", "legacy-migrated-duplicate", "legacy-probable-duplicate", "legacy-unique-idea")
            if cls == "legacy-original-absorbed" and not DATE_FILE_RE.match(p.stem):
                is_idea = False
                c["legacy_class"] = cls = "legacy-support-absorbed"
                recon[-1]["class"] = cls
            if is_idea:
                legacy_cards.append(c)
                self.cards[c["id"]] = c
                for t in targets:
                    if t in self.cards:
                        self.cards[t]["legacy_links"].append({"id": c["id"], "rel": rel, "class": cls})
            else:
                c["support_asset"] = self._asset(p)
                recon[-1]["asset_url"] = c["support_asset"]["url"]
        for p in legacy_other:
            rel = p.relative_to(self.root).as_posix()
            rp = str(p.resolve())
            refs = list(referenced.get(rp, []))
            for anc in p.resolve().parents:
                if anc == self.root:
                    break
                refs += referenced.get(str(anc), [])
            att = cur_att.get((p.name, p.stat().st_size))
            a = self._asset(p)
            if att:
                cls = "legacy-asset-copy-in-current"
            elif refs:
                cls = "legacy-asset-referenced"
            else:
                cls = "legacy-asset-unlinked"
            recon.append({"rel": rel, "class": cls, "targets": sorted({x for x, _ in refs} | ({att} if att else set())), "asset_url": a["url"]})
            d, sl = parse_date_file(p.stem)
            if d:
                tok = sl.split("-")[:2]
                for lc in legacy_cards:
                    if Path(lc["abs"]).parent == p.parent and lc["date"] == d and lc["slug"].split("-")[:2] == tok:
                        b = dict(a)
                        b["nearby"] = True
                        lc["assets"].append(b)
        all_by_abs = {str(Path(x["abs"]).resolve()): x for x in self.cards.values()}
        for c in current_cards:
            cdir = Path(c["abs"]).parent
            for r in c["related"]:
                cands = [m.group(1).strip("`'\"()[]") for m in re.finditer(r"([^\s`(\[]*?\.md)\b", r["text"])]
                cands += [str(x) for x in find_root_paths(r["text"], self.root)]
                for cand in cands:
                    bases = [Path("/")] if cand.startswith("/") else [cdir, self.current, self.root]
                    hit = None
                    for b in bases:
                        try:
                            tp = (b / cand).resolve()
                        except OSError:
                            continue
                        if str(tp) in all_by_abs:
                            hit = all_by_abs[str(tp)]
                            break
                    if hit is None:
                        continue
                    r["path"] = hit["abs"]
                    if hit["scope"] == "legacy" and len(hit["duplicate_of"]) == 1:
                        r["legacy_id"] = hit["id"]
                        r["target_id"] = hit["duplicate_of"][0]
                    else:
                        r["target_id"] = hit["id"]
                    break
                if r["target_id"] is None and cands:
                    r["path"] = cands[0]
        manifest = load_json(self.covers_dir / "manifest.json", {}).get("covers", {})
        self.cover_files.clear()

        missing = load_json(self.covers_dir / "manifest.json", {}).get("missing", {})

        def cover_for(rel):
            key = cover_key(rel)
            e = manifest.get(key)
            if not e or e.get("kind") not in LIVE_COVER_KINDS or e.get("illustrative"):
                return None
            f = (self.covers_dir / str(e.get("file", ""))).resolve()
            if self.covers_dir not in f.parents or not f.is_file() or f.suffix.lower() not in (".jpg", ".jpeg", ".png", ".webp"):
                return None
            self.cover_files[key] = f
            return {"url": f"/api/cover/{key}.jpg?v={str(e.get('sha256', ''))[:10]}", "kind": e.get("kind"),
                    "illustrative": bool(e.get("illustrative")), "caption": e.get("caption"), "width": e.get("width"),
                    "height": e.get("height"), "source_path": e.get("source_path"), "source_url": e.get("source_url"),
                    "media_url": e.get("media_url"), "method": e.get("method")}

        def no_cover(c):
            why = (missing.get(cover_key(c["rel"])) or {}).get("reason")
            if not c.get("source_link"):
                return {"label": "Conversation idea", "detail": "No source image", "reason": why or "Saved from a conversation; no source link or media"}
            return {"label": "No source image", "detail": prettyhost(c["source_link"]), "reason": why or "The original source has no public image"}
        tr = display.load_translations(self.covers_dir.parent / "translations.json")
        ed = display.load_edits(self.covers_dir.parent / "display-edits.json")
        lang = display.load_language(self.covers_dir.parent / "display.json")
        for c in self.cards.values():
            display.normalize_card(c, tr, ed, lang)
            c["excerpt"] = make_excerpt(c["sections"])
            c["source_link"] = source_link(c)
            if c["scope"] == "current":
                c["cover"] = cover_for(c["rel"])
                c["no_cover"] = None if c["cover"] else no_cover(c)
        for c in self.cards.values():
            if c["scope"] == "legacy":
                tgt = next((self.cards[t] for t in c["duplicate_of"] if t in self.cards and self.cards[t]["scope"] == "current"), None)
                c["cover"] = dict(tgt["cover"], inherited_from=tgt["id"]) if tgt and tgt.get("cover") else None
                c["no_cover"] = None if c["cover"] else (tgt["no_cover"] if tgt else no_cover(c))
        for c in list(self.cards.values()):
            imgs = [a for a in c["assets"] if a["kind"] == "image"]
            vids = [a for a in c["assets"] if a["kind"] == "video"]
            c["image"] = imgs[0]["url"] if imgs else None
            c["image_is_placeholder"] = not imgs
            c["image_count"] = len(imgs)
            c["video_count"] = len(vids)
            c["search_blob"] = norm_text("\n".join([
                c["title"], c["rel"], c["abs"], c["raw"], " ".join(c["tags"]), c.get("legacy_class") or "",
                " ".join(a["name"] for a in c["assets"]), c["status"] or "", c["category"] or "", c["date"] or "",
            ]))
        cur = [c for c in self.cards.values() if c["scope"] == "current"]
        leg = [c for c in self.cards.values() if c["scope"] == "legacy"]
        counts = {
            "current_cards": len(cur),
            "current_by_category": _count(c["category"] for c in cur),
            "current_by_status": _count(c["status"] for c in cur),
            "current_with_score": sum(1 for c in cur if c["score"] and c["score"]["total"] is not None),
            "current_low_confidence": sum(1 for c in cur if c["score"] and c["score"]["low_confidence"]),
            "current_with_real_image": sum(1 for c in cur if not c["image_is_placeholder"]),
            "current_without_saved_image": sum(1 for c in cur if c["image_is_placeholder"]),
            "current_with_cover": sum(1 for c in cur if c.get("cover")),
            "cover_kinds": _count(c["cover"]["kind"] for c in cur if c.get("cover")),
            "legacy_with_cover": sum(1 for c in leg if c.get("cover")),
            "current_without_cover": sum(1 for c in cur if not c.get("cover")),
            "current_with_source_link": sum(1 for c in cur if c.get("source_link")),
            "current_image_files": sum(1 for c in cur for a in c["assets"] if a["kind"] == "image" and not a.get("linked")),
            "current_video_files": sum(1 for c in cur for a in c["assets"] if a["kind"] == "video" and not a.get("linked")),
            "current_cards_with_files_dir": sum(1 for c in cur if Path(c["abs"]).with_name(Path(c["abs"]).stem + "-files").is_dir()),
            "legacy_idea_records": len(leg),
            "legacy_by_class": _count(c["legacy_class"] for c in leg),
            "reconciliation_by_class": _count(r["class"] for r in recon),
            "files_considered": len(recon),
        }
        return {
            "generated_at": datetime.now(timezone.utc).isoformat(), "build_ms": int((time.time() - t0) * 1000),
            "root": str(self.root), "current_root": str(self.current),
            "cards": sorted(self.cards.values(), key=lambda c: (c["scope"] != "current", c["date"] or "", c["title"]), reverse=False),
            "reconciliation": recon, "counts": counts,
        }


def _count(it):
    out = {}
    for x in it:
        k = x if x is not None else "(none)"
        out[k] = out.get(k, 0) + 1
    return dict(sorted(out.items()))


def _safe_name(n: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "_", n)[:80] or "file"


def default_avoid(owner: dict | None = None) -> list[str]:
    return ow.default_avoid(owner or ow.load_owner(APP_DIR))


def default_done(owner: dict | None = None) -> str:
    return ow.default_done(owner or ow.load_owner(APP_DIR))


DEFAULT_AVOID = ow.default_avoid(ow.GENERIC)
DEFAULT_DONE = ow.default_done(ow.GENERIC)


def load_json(path: Path, default):
    try:
        return json.loads(path.read_text("utf-8"))
    except (OSError, ValueError):
        return default


def load_blocked_bot_patterns(app_dir: Path | None = None, bots_data: dict | None = None) -> list[re.Pattern]:
    app_dir = Path(app_dir or APP_DIR)
    raw: list[str] = []
    try:
        owner = json.loads((app_dir / "owner.json").read_text("utf-8"))
        if isinstance(owner, dict) and isinstance(owner.get("blocked_bot_patterns"), list):
            raw.extend(owner["blocked_bot_patterns"])
    except (OSError, ValueError):
        pass
    data = bots_data
    if data is None:
        data = load_json(app_dir / "bots.json", {})
    if isinstance(data, dict) and isinstance(data.get("blocked_bot_patterns"), list):
        raw.extend(data["blocked_bot_patterns"])
    out = []
    for item in raw:
        if not isinstance(item, str) or not item.strip():
            continue
        try:
            out.append(re.compile(item))
        except re.error:
            continue
    return out


def bot_blocked(name: str, description: str = "", patterns: list[re.Pattern] | None = None) -> bool:
    if not patterns:
        return False
    blob = (name or "", (description or "")[:300])
    return any(p.search(blob[0]) or p.search(blob[1]) for p in patterns)


def load_bots(path: Path | None = None) -> list[dict]:
    path = Path(path) if path is not None else (APP_DIR / "bots.json")
    data = load_json(path, {"bots": []})
    patterns = load_blocked_bot_patterns(path.parent, data)
    out = []
    for b in data.get("bots", []):
        bid, name = str(b.get("id", "")).strip(), str(b.get("name", "")).strip()
        if not re.fullmatch(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", bid) or not name:
            continue
        if bot_blocked(name, str(b.get("role", "")), patterns):
            continue
        out.append({"id": bid, "name": name, "role": str(b.get("role", ""))[:200]})
    return out


def build_brief(card: dict, bot: dict, task: str, avoid: list[str], done_when: str, owner: dict | None = None) -> str:
    owner = owner or ow.load_owner(APP_DIR)
    srcs = [f"- Card file: {card['abs']}"]
    for a in card["assets"]:
        srcs.append(f"- Attachment ({a['kind']}): {a['abs']}")
    for op in card.get("original_paths", []):
        srcs.append(f"- Original card: {op}")
    for u in card["source_urls"] or card["urls"]:
        srcs.append(f"- Source URL: {u}")
    score = card["score"]
    score_line = "no saved score" if not score or score["total"] is None else \
        f"{score['total']:g}/{score['max']:g} (saved; low-confidence components present: {'yes' if score['low_confidence'] else 'no'})"
    parts = [
        "# Idea handoff brief",
        "",
        f"Recipient: {bot['name']} ({bot['id']})",
        f"Requested by: {owner.get('display_name') or 'the owner'}, via the local Ideas Dashboard",
        "",
        f"## {owner.get('possessive') or 'the owner\'s'} requested task",
        task.strip(),
        "",
        "## Idea summary",
        f"- Title: {card['title']}",
        f"- Date: {card.get('date_raw') or card.get('date') or 'unknown'}",
        f"- Status: {card.get('status_raw') or 'unknown'}",
        f"- Category: {card.get('category') or 'unknown'}",
        f"- Tags: {'; '.join(card['tags']) or 'none'}",
        f"- Score: {score_line}",
        "",
        "## Sources (local paths on this computer and source links)",
        *srcs,
        "",
        "## Avoid",
        *[f"- {x}" for x in avoid if x.strip()],
        "",
        "## Done when",
        done_when.strip(),
        "",
        "## Full saved card (verbatim)",
        *([f"(Encoding note: {', '.join(card['warnings'])}. The exact file bytes are at the card path above.)"] if card.get("warnings") else []),
        "````markdown",
        card["raw"].rstrip("\n"),
        "````",
        "",
    ]
    return "\n".join(parts)


class _Previews:
    def __init__(self, keep: int = 4):
        self.keep, self.items, self.lock = keep, {}, threading.Lock()

    def put(self, doc: bytes) -> str:
        tok = secrets.token_hex(16)
        with self.lock:
            self.items[tok] = doc
            while len(self.items) > self.keep:
                self.items.pop(next(iter(self.items)))
        return tok

    def get(self, tok: str):
        with self.lock:
            return self.items.get(tok)


class App:
    def __init__(self, root: Path, port: int, handoff_dir: Path | None = None, config_path: Path | None = None, notifier=None,
                 covers_dir: Path | None = None, sending_enabled: bool | None = None, auto_covers: bool = False,
                 owner: dict | None = None, current_dirname: str | None = None, bots_path: Path | None = None,
                 legacy_dirnames: list[str] | None = None):
        self.owner = owner if owner is not None else ow.load_owner(APP_DIR)
        self.bots_path = Path(bots_path) if bots_path else (APP_DIR / "bots.json")
        self.link_dir = APP_DIR
        import arrivals
        self.arrivals = arrivals.Arrivals(APP_DIR)
        import card_status
        self.statuses = card_status.StatusStore(APP_DIR)
        same_store = False
        try:
            same_store = ow.resolve_ideas_root(APP_DIR, self.owner).resolve() == Path(root).resolve()
        except Exception:
            same_store = False
        if current_dirname is None and "current_dirname" in self.owner and self.owner["current_dirname"] is not None and same_store:
            current_dirname = self.owner["current_dirname"]
        if legacy_dirnames is None and same_store:
            legacy_dirnames = self.owner.get("legacy_dirnames") or []
        self.index = Index(root, covers_dir, current_dirname=current_dirname, legacy_dirnames=legacy_dirnames)
        self.share_previews = _Previews()
        self.sending_enabled = SENDING_ENABLED if sending_enabled is None else sending_enabled
        self.queue = hq.Queue(handoff_dir or (APP_DIR / "handoffs"), config_path or (APP_DIR / "webhook-config.json"),
                              notifier or hq.notify_webhook)
        self.port = port
        self.token = secrets.token_urlsafe(24)
        self.last = None
        self.auto_covers = auto_covers
        self.cover_lock = threading.Lock()
        self.cover_running = False
        self.cover_done_sig = None
        self.cover_last = None

    def allowed_hosts(self):
        return {f"127.0.0.1:{self.port}", f"localhost:{self.port}"}

    def allowed_origins(self):
        return {f"http://127.0.0.1:{self.port}", f"http://localhost:{self.port}"}

    def snapshot(self):
        self.last = self.index.build()
        self.statuses.apply(self.last["cards"])
        import card_status
        stale = [c for c in self.last["cards"] if c.get("scope") == "current" and c.get("status_file") == card_status.NEW and c.get("status_set")]
        cleared = False
        for c in stale:
            try:
                cleared = self.clear_new(c) or cleared
            except OSError:
                pass
        if cleared:
            self.last = self.index.build()
            self.statuses.apply(self.last["cards"])
        if isinstance(self.last.get("counts"), dict):
            self.last["counts"]["current_by_status"] = _count(c["status"] for c in self.last["cards"] if c["scope"] == "current")
        return self.last

    def clear_new(self, card: dict) -> bool:
        import card_status
        p = Path(card["abs"]); old = hashlib.sha256(p.read_bytes()).hexdigest()
        changed = card_status.clear_new_status(p)
        if changed or card.get("status_file") == card_status.NEW:
            card["sha256"] = hashlib.sha256(p.read_bytes()).hexdigest(); card["bytes"] = p.stat().st_size
            card["raw"] = read_text(p)[0]
            if changed and self.index.covers_dir is not None:
                try:
                    display.rekey_edits(Path(self.index.covers_dir).parent / "display-edits.json", card.get("rel") or "", old, card["sha256"])
                except OSError:
                    pass
            if "Status" in (card.get("meta") or {}):
                card["meta"]["Status"] = ""
            card["status_file"] = card["status_raw_file"] = None
            if card.get("arrival"):
                card["arrival"]["new"] = False
            self.statuses.apply([card])
        return changed

    def tree_sig(self) -> str:
        h = hashlib.sha1()
        root = self.index.root
        dirs = [self.index.current] + ow.legacy_paths(root, self.index.legacy_dirnames)
        for d in dirs:
            if not d.is_dir():
                continue
            for dp, dn, fn in os.walk(d):
                dn.sort()
                for f in sorted(fn):
                    try:
                        st = os.lstat(os.path.join(dp, f))
                    except OSError:
                        continue
                    h.update(f"{dp}/{f}|{st.st_size}|{st.st_mtime_ns}\n".encode("utf-8", "surrogateescape"))
        for f in (APP_DIR / "bots.json",):
            try:
                st = f.stat(); h.update(f"{f}|{st.st_size}|{st.st_mtime_ns}".encode())
            except OSError:
                pass
        return h.hexdigest()

    def manifest_sig(self) -> str:
        try:
            st = (self.index.covers_dir / "manifest.json").stat()
            return f"{st.st_size}:{st.st_mtime_ns}"
        except OSError:
            return "-"

    def check(self) -> dict:
        t = self.tree_sig()
        if self.auto_covers and t != self.cover_done_sig:
            with self.cover_lock:
                if not self.cover_running:
                    self.cover_running = True
                    threading.Thread(target=self._covers, args=(t,), daemon=True).start()
        return {"app": "ideas-dashboard",
                "version": hashlib.sha1(f"{t}|{self.manifest_sig()}|{self.statuses.sig()}".encode()).hexdigest()[:16],
                "covers_updating": self.cover_running, "covers_last": self.cover_last}

    def _covers(self, sig):
        try:
            import build_covers
            res = build_covers.update(Index(self.index.root, self.index.covers_dir, current_dirname=self.index.current_dirname, legacy_dirnames=self.index.legacy_dirnames).build(), self.index.covers_dir)
            self.cover_last = {"at": datetime.now().astimezone().isoformat(timespec="seconds"), "built": res["built"],
                               "problems": len(res["problems"])}
            if res["built"] or res["problems"]:
                sys.stderr.write(f"{datetime.now():%H:%M:%S} covers: built {res['built']}, kept {res['kept']}, problems {res['problems']}\n")
        except (Exception, SystemExit) as ex:
            self.cover_last = {"at": datetime.now().astimezone().isoformat(timespec="seconds"), "error": f"{type(ex).__name__}: {ex}"[:200]}
            sys.stderr.write(f"cover update failed: {ex}\n")
        finally:
            self.cover_done_sig = sig
            with self.cover_lock:
                self.cover_running = False


CSP = ("default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data: blob:; media-src 'self'; "
       "connect-src 'self'; font-src 'self'; frame-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")


def make_handler(app: App):
    class H(BaseHTTPRequestHandler):
        server_version = "IdeasDashboard/0.1.1"
        sys_version = ""

        def log_message(self, fmt, *args):
            if self.path.startswith("/api/version"):
                return
            sys.stderr.write("%s %s\n" % (datetime.now().strftime("%H:%M:%S"), fmt % args))

        def _hdrs(self, status, ctype, length=None, extra=None, csp=None):
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            if length is not None:
                self.send_header("Content-Length", str(length))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            if "Cache-Control" not in (extra or {}):
                self.send_header("Cache-Control", "no-store")
            self.send_header("Cross-Origin-Resource-Policy", "same-origin")
            self.send_header("Content-Security-Policy", csp or CSP)
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()

        def _send(self, status, body: bytes, ctype, extra=None, csp=None):
            self._hdrs(status, ctype, len(body), extra, csp)
            if self.command != "HEAD":
                self.wfile.write(body)

        def _json(self, status, obj):
            self._send(status, json.dumps(obj, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

        def _host_ok(self):
            return self.headers.get("Host", "") in app.allowed_hosts()

        def do_HEAD(self):
            self.do_GET()

        def do_GET(self):
            if not self._host_ok():
                return self._json(421, {"error": "bad host"})
            u = urlparse(self.path)
            path = u.path
            if path in ("/", "/index.html"):
                return self._index_html()
            if path in ("/favicon.ico", "/apple-touch-icon.png"):
                return self._static("icons" + path)
            if path.startswith("/static/"):
                return self._static(path[len("/static/"):])
            if path == "/api/version":
                return self._json(200, app.check())
            m = re.fullmatch(r"/api/share/preview/([0-9a-f]{32})", path)
            if m:
                import card_html
                doc = app.share_previews.get(m.group(1))
                if doc is None:
                    return self._json(404, {"error": "preview expired"})
                return self._send(200, doc, "text/html; charset=utf-8", csp=card_html.CSP + "; sandbox; frame-ancestors 'self'")
            if path == "/api/index":
                snap = app.snapshot()
                payload = dict(snap)
                payload["bots"] = load_bots(app.bots_path)
                payload["owner"] = ow.public_owner(app.owner)
                conn = app.queue.connection() if app.sending_enabled else {"configured": False, "label": "Sending is turned off"}
                payload["handoff"] = {"connection": conn, "sending_enabled": app.sending_enabled, "token": app.token}
                app.arrivals.annotate(payload["cards"])
                for c in payload["cards"]:
                    if "arrival" in c:
                        c["arrival"]["new"] = c.get("status") == "new"
                return self._json(200, payload)
            m = re.fullmatch(r"/api/raw/([0-9a-f]{12})", path)
            if m:
                if app.last is None:
                    app.snapshot()
                c = app.index.cards.get(m.group(1))
                if not c:
                    return self._json(404, {"error": "unknown card"})
                try:
                    data = Path(c["abs"]).read_bytes()
                except OSError:
                    return self._json(404, {"error": "missing"})
                return self._send(200, data, "text/plain; charset=utf-8")
            if path == "/api/handoffs":
                return self._json(200, {"connection": app.queue.connection(), "requests": app.queue.list()})
            m = re.fullmatch(r"/api/handoffs/([0-9a-f-]{36})", path)
            if m:
                if not hq.UUID_RE.match(m.group(1)):
                    return self._json(404, {"error": "unknown request"})
                return self._json(200, app.queue.read(m.group(1)))
            m = re.fullmatch(r"/api/asset/([0-9a-f]{12})(?:/[^/]*)?", path)
            if m:
                return self._asset(m.group(1), parse_qs(u.query))
            m = re.fullmatch(r"/api/cover/([0-9a-f]{16})\.jpg", path)
            if m:
                if app.last is None:
                    app.snapshot()
                f = app.index.cover_files.get(m.group(1))
                if f is None or not f.is_file():
                    return self._json(404, {"error": "no cover"})
                ctype = {".png": "image/png", ".webp": "image/webp"}.get(f.suffix.lower(), "image/jpeg")
                return self._send(200, f.read_bytes(), ctype, {"Cache-Control": "private, max-age=31536000, immutable"})
            return self._json(404, {"error": "not found"})

        def _index_html(self):
            html_t = (STATIC_DIR / "index.html").read_text("utf-8")
            ver = hashlib.sha256(b"".join((STATIC_DIR / f).read_bytes() for f in ("app.css", "app.js"))).hexdigest()[:12]
            return self._send(200, html_t.replace("{{v}}", ver).encode("utf-8"), "text/html; charset=utf-8")

        def _static(self, name):
            base = STATIC_DIR.resolve()
            p = (base / unquote(name)).resolve()
            if base not in p.parents or not p.is_file():
                return self._json(404, {"error": "not found"})
            ctype = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
                     ".css": "text/css; charset=utf-8", ".svg": "image/svg+xml", ".png": "image/png",
                     ".ico": "image/x-icon"}.get(p.suffix.lower(), "application/octet-stream")
            extra = {"Cache-Control": "public, max-age=86400"} if p.suffix.lower() in (".png", ".ico") else None
            return self._send(200, p.read_bytes(), ctype, extra)

        def _asset(self, aid, q):
            if app.last is None:
                app.snapshot()
            p = app.index.assets.get(aid)
            if p is None:
                return self._json(404, {"error": "unknown asset"})
            root = app.index.root
            try:
                rp = p.resolve(strict=True)
            except OSError:
                return self._json(404, {"error": "missing"})
            if root not in rp.parents or p.is_symlink() or not rp.is_file():
                return self._json(403, {"error": "forbidden"})
            ext = rp.suffix.lower()
            want_dl = "download" in q
            extra = {"Content-Security-Policy": "sandbox; default-src 'none'; img-src 'self'; media-src 'self'; style-src 'unsafe-inline'"}
            if want_dl:
                ctype = "application/octet-stream"
                extra["Content-Disposition"] = f'attachment; filename="{_safe_name(rp.name)}"'
            elif ext in INLINE_TYPES:
                ctype = INLINE_TYPES[ext]
            elif ext in TEXT_EXT or ext in (".html", ".htm"):
                ctype = "text/plain; charset=utf-8"
            else:
                ctype = "application/octet-stream"
                extra["Content-Disposition"] = f'attachment; filename="{_safe_name(rp.name)}"'
            size = rp.stat().st_size
            rng = self.headers.get("Range")
            start, end = 0, size - 1
            status = 200
            if rng:
                mm = re.fullmatch(r"bytes=(\d*)-(\d*)", rng.strip())
                if not mm or (mm.group(1) == "" and mm.group(2) == ""):
                    return self._send(416, b"", "text/plain", {"Content-Range": f"bytes */{size}"})
                if mm.group(1) == "":
                    start = max(0, size - int(mm.group(2)))
                else:
                    start = int(mm.group(1))
                    if mm.group(2):
                        end = min(int(mm.group(2)), size - 1)
                if start > end or start >= size:
                    return self._send(416, b"", "text/plain", {"Content-Range": f"bytes */{size}"})
                status = 206
                extra["Content-Range"] = f"bytes {start}-{end}/{size}"
            extra["Accept-Ranges"] = "bytes"
            length = end - start + 1
            self._hdrs(status, ctype, length, extra)
            if self.command == "HEAD":
                return
            with open(rp, "rb") as f:
                f.seek(start)
                left = length
                while left > 0:
                    chunk = f.read(min(1 << 16, left))
                    if not chunk:
                        break
                    try:
                        self.wfile.write(chunk)
                    except (BrokenPipeError, ConnectionResetError):
                        return
                    left -= len(chunk)

        def do_POST(self):
            if not self._host_ok():
                return self._json(421, {"error": "bad host"})
            if self.headers.get("Origin", "") not in app.allowed_origins():
                return self._json(403, {"error": "bad origin"})
            if self.headers.get("X-Ideas-Token", "") != app.token:
                return self._json(403, {"error": "bad token"})
            if not (self.headers.get("Content-Type", "").split(";")[0].strip() == "application/json"):
                return self._json(415, {"error": "json required"})
            try:
                n = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                n = -1
            if n < 0 or n > MAX_POST:
                return self._json(413, {"error": "too large"})
            try:
                body = json.loads(self.rfile.read(n).decode("utf-8") or "{}")
                assert isinstance(body, dict)
            except Exception:
                return self._json(400, {"error": "bad json"})
            path = urlparse(self.path).path
            if path not in ("/api/brief", "/api/handoff", "/api/share", "/api/share/publish", "/api/share/delete", "/api/share/native", "/api/seen", "/api/status"):
                return self._json(404, {"error": "not found"})
            if app.last is None:
                app.snapshot()
            card = app.index.cards.get(str(body.get("card_id", "")))
            if path == "/api/status":
                import card_status
                st = str(body.get("status", ""))
                if not card or card.get("scope") != "current":
                    return self._json(400, {"error": "unknown idea"})
                if st not in card_status.CHOICES:
                    return self._json(400, {"error": "unknown status"})
                try:
                    if card.get("status_file") == card_status.NEW:
                        app.clear_new(card)
                    app.statuses.set(card, st)
                except OSError:
                    return self._json(500, {"error": "Couldn't save the status on this computer."})
                return self._json(200, {"ok": True, "status": card["status"], "status_raw": card["status_raw"], "status_file": card.get("status_file")})
            if path == "/api/seen":
                if not card:
                    return self._json(400, {"error": "unknown idea"})
                cleared = False
                if card.get("scope") == "current":
                    try:
                        cleared = app.clear_new(card)
                    except OSError:
                        return self._json(500, {"error": "Couldn't clear the New status on this computer."})
                app.arrivals.ack(card["id"])
                return self._json(200, {"ok": True, "cleared": cleared, "status": card.get("status"), "status_raw": card.get("status_raw")})
            if path == "/api/share":
                return self._share(card, body)
            if path == "/api/share/publish":
                return self._publish(card, body)
            if path == "/api/share/delete":
                return self._unpublish(body)
            if path == "/api/share/native":
                return self._native_share(card, body)
            bots = {b["id"]: b for b in load_bots(app.bots_path)}
            bot = bots.get(str(body.get("recipient_id", "")))
            task = str(body.get("task", ""))[:8000]
            done = str(body.get("done_when", "") or default_done(app.owner))[:4000]
            avoid = body.get("avoid")
            avoid = [str(x)[:1000] for x in avoid][:30] if isinstance(avoid, list) else list(default_avoid(app.owner))
            missing = [k for k, v in (("idea", card), ("recipient", bot), ("task", task.strip())) if not v]
            if missing:
                return self._json(400, {"error": "missing required fields", "missing": missing, "sent": False})
            brief = build_brief(card, bot, task, avoid, done, owner=app.owner)
            digest = hashlib.sha256(brief.encode("utf-8")).hexdigest()
            rid = hq.request_id_for(digest)
            if path == "/api/brief":
                return self._json(200, {"brief": brief, "sha256": digest, "request_id": rid, "sent": False,
                                        "connection": app.queue.connection(), "existing": app.queue.read(rid)})
            if body.get("confirm") is not True or body.get("brief_sha256") != digest or body.get("request_id") != rid:
                return self._json(409, {"error": "explicit confirmation of the exact previewed brief required", "sent": False})
            if not app.sending_enabled:
                return self._json(503, {"status": "sending_disabled", "message": "Sending is turned off. Copy or download the brief instead.", "sent": False})
            status, res = app.queue.submit(recipient=bot, card=card, task=task, avoid=avoid, done_when=done,
                                           brief=brief, brief_sha256=digest)
            res["sent"] = res.get("state") == "sent"
            return self._json(status, res)

        def _share_inputs(self, card, body):
            import share
            opts = body.get("options")
            opts = opts if isinstance(opts, dict) else {}
            clean = {k: bool(opts[k]) for k in share.TOGGLES if k in opts}
            if isinstance(opts.get("summary_text"), str):
                clean["summary_text"] = opts["summary_text"][:4000]
            if isinstance(opts.get("notes"), list):
                clean["notes"] = [n for n in opts["notes"][:50] if isinstance(n, int)]
            if isinstance(opts.get("media"), list):
                clean["media"] = [str(x) for x in opts["media"][:100] if isinstance(x, str)]
            idx = app.index
            ids = set(idx.cards) | set(idx.cover_files) | {c.get("sha256") or "" for c in idx.cards.values()}
            cover_path = None
            m = re.match(r"/api/cover/([0-9a-f]{16})\.jpg", (card.get("cover") or {}).get("url") or "")
            if m:
                cover_path = idx.cover_files.get(m.group(1))
            return clean, ids, cover_path

        def _share(self, card, body):
            if card is None:
                return self._json(400, {"error": "unknown idea", "sent": False})
            import share, sharelink
            clean, ids, cover_path = self._share_inputs(card, body)
            try:
                res = share.export(card, clean, ids, cover_path)
            except share.ShareError as e:
                return self._json(400, {"error": str(e), "sent": False})
            except Exception as e:
                return self._json(500, {"error": "export failed: " + type(e).__name__, "sent": False})
            res["offered_notes"] = share.offered_notes(card)
            res["offered_media"] = [{k: m[k] for k in ("id", "kind", "label", "size", "default")} for m in share.offered_media(card)]
            res["preview_url"] = "/api/share/preview/" + app.share_previews.put(res["html"].encode("utf-8"))
            res["defaults"] = share.DEFAULTS
            res["has_cover"] = bool(card.get("cover"))
            res["has_source"] = bool(share.public_url(card.get("source_link")))
            res["link"] = sharelink.status(app.link_dir)
            import native_share
            res["native_share"] = native_share.available(app.link_dir)
            try:
                sel = sharelink.selection_key(card, clean, ids, cover_path)
            except Exception:
                sel = None
            res["links"] = sharelink.links_for(app.link_dir, card["id"], sel)
            return self._json(200, res)

        def _native_share(self, card, body):
            if card is None:
                return self._json(400, {"error": "unknown idea", "opened": False})
            if body.get("confirm") is not True:
                return self._json(400, {"error": "confirm required", "opened": False})
            import share, native_share
            if not native_share.available(app.link_dir):
                return self._json(501, {"error": "The Mac share menu isn't available on this computer.", "opened": False})
            clean, ids, cover_path = self._share_inputs(card, body)
            try:
                res = share.export(card, clean, ids, cover_path)
                p = native_share.save(app.link_dir, res["html"], res["filename"])
                native_share.show(app.link_dir, p)
            except share.ShareError as e:
                return self._json(400, {"error": str(e), "opened": False})
            except Exception as e:
                msg = str(e) if isinstance(e, RuntimeError) else "Couldn't open the share menu (" + type(e).__name__ + ")."
                return self._json(500, {"error": msg, "opened": False})
            return self._json(200, {"opened": True, "filename": res["filename"], "bytes": res["bytes"],
                                    "sha256": hashlib.sha256(res["html"].encode("utf-8")).hexdigest()})

        def _publish(self, card, body):
            if card is None:
                return self._json(400, {"error": "unknown idea", "published": False})
            if body.get("confirm") is not True:
                return self._json(400, {"error": "confirm required", "published": False})
            import sharelink
            clean, ids, cover_path = self._share_inputs(card, body)
            try:
                res = sharelink.create_link(card, clean, ids, cover_path, app.link_dir)
            except sharelink.LinkError as e:
                return self._json(502, {"error": str(e), "published": False})
            except Exception as e:
                return self._json(500, {"error": "No link was made (" + type(e).__name__ + ").", "published": False})
            return self._json(200, {"published": True, **res})

        def _unpublish(self, body):
            if body.get("confirm") is not True:
                return self._json(400, {"error": "confirm required"})
            import sharelink
            try:
                return self._json(200, sharelink.delete_link(app.link_dir, str(body.get("link_id", ""))))
            except sharelink.LinkError as e:
                return self._json(502, {"error": str(e)})

        def do_PUT(self):
            self._json(405, {"error": "method not allowed"})
        do_DELETE = do_PATCH = do_OPTIONS = do_PUT

    return H


def pick_port(preferred: int | None) -> int:
    cands = [preferred] if preferred else list(range(8765, 8800))
    for p in cands:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind(("127.0.0.1", p))
                return p
            except OSError:
                continue
    raise SystemExit("no free port")


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=None, help="ideas store (defaults to the path in owner.json)")
    ap.add_argument("--port", type=int, default=0)
    ap.add_argument("--state-file", default=str(APP_DIR / "server-state.json"))
    ap.add_argument("--covers", default=str(APP_DIR / "covers"))
    ap.add_argument("--no-auto-covers", action="store_true", help="don't build covers from saved card media automatically")
    a = ap.parse_args(argv)
    own = ow.load_owner(APP_DIR)
    root = Path(a.root) if a.root else ow.resolve_ideas_root(APP_DIR, own)
    port = pick_port(a.port or None)
    app = App(root, port, covers_dir=Path(a.covers), auto_covers=not a.no_auto_covers, owner=own)
    app.check()
    srv = ThreadingHTTPServer(("127.0.0.1", port), make_handler(app))
    srv.daemon_threads = True
    url = f"http://127.0.0.1:{port}/"
    state = {"pid": os.getpid(), "port": port, "url": url, "root": str(app.index.root),
             "started": datetime.now().astimezone().isoformat()}
    if a.state_file:
        Path(a.state_file).write_text(json.dumps(state, indent=2), "utf-8")
    print(f"Ideas Dashboard serving {url} (pid {os.getpid()})", flush=True)
    import sharelink
    sharelink.enroll_in_background(APP_DIR)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
