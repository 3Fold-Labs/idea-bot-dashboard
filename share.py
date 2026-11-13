"""Build the shared card for an idea."""
from __future__ import annotations

import base64
import os
import sys
import io
import ipaddress
import json
import re
import unicodedata
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

try:
    from PIL import Image, ImageDraw, ImageFont
except ImportError:
    Image = ImageDraw = ImageFont = None

import localpaths

SCHEMA = "ideas-dashboard.shared-idea.v1"
TOGGLES = ("cover", "summary", "source", "category", "date", "status", "tags", "score")
DEFAULTS = {"cover": True, "summary": True, "source": True, "category": True, "date": False, "status": False, "tags": False, "score": False}
PUBLIC_DEFAULT = re.compile(r"^(source gist|the idea|idea|what it is|description|overview|source summary)\s*:?\s*$", re.I)
RESEARCH_PARA = re.compile(r"^\W*(not a duplicate|duplicate|dedup|watched via|read in full|coverage:|prior version|original research|"
                           r"local (source )?(video|media|file)s?|saved (video|media|file)s?|no outside (article|source)|thread replies|"
                           r"author self-reply|self-reply|author replies|author thread notes|replies \(|screenshot of comments)", re.I)
RESEARCH_OFFSET = 1000
MEDIA_KINDS = {"video": {".mp4": "video/mp4", ".m4v": "video/mp4", ".mov": "video/quicktime", ".webm": "video/webm"},
               "image": {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".gif": "image/gif", ".webp": "image/webp"}}
NOT_OFFERED = re.compile(r"^(score|related cards|supporting files|original card|original|source url|source urls|files)\b", re.I)
MAX_SUMMARY, MAX_TITLE, MAX_NOTE = 4000, 300, 200000

PATH_RE = localpaths.PATH_RE
_STOP = localpaths._STOP
LOCAL_URL_RE = re.compile(r"\b(?:https?|wss?|ftp)://(?:localhost|[\w-]+\.local|[\w-]+\.internal|[\w-]+\.lan|127(?:\.\d+){3}|0\.0\.0\.0|\[[0-9a-f:]*\]|10(?:\.\d+){3}|192\.168(?:\.\d+){2}|172\.(?:1[6-9]|2\d|3[01])(?:\.\d+){2}|169\.254(?:\.\d+){2})(?::\d+)?" + _STOP + r"*", re.I)
SECRET_RE = re.compile(
    r"\bsk-[A-Za-z0-9_-]{16,}|\bghp_[A-Za-z0-9]{20,}|\bgithub_pat_\w{20,}|\bxox[abprs]-[\w-]{10,}|\bAKIA[0-9A-Z]{16}\b|\bAIza[\w-]{30,}"
    r"|\beyJ[\w-]{8,}\.[\w-]{8,}\.[\w-]{8,}|(?i:\bbearer\s+[\w.~+/=-]{12,})"
    r"|(?i:\b(?:api[_-]?key|access[_-]?token|auth[_-]?token|token|secret|client[_-]?secret|password|passwd|pwd)\s*[:=]\s*\S+)"
    r"|-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?(?:-----END [A-Z ]*PRIVATE KEY-----|$)")
UUID_RE = re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b", re.I)
CARD_LINK_RE = re.compile(r"#card=[0-9a-f]{6,}|/api/[\w/.-]*", re.I)
EMAIL_RE = re.compile(r"\b[\w.+-]+@[\w-]+(?:\.[\w-]+)+\b")
REMOVED = "[removed]"
PATH_TAIL_RE = re.compile(r"\[removed\](?:[ ,]{1,2}[^\s/\[\]]{1,40}){0,3}[ ,]{1,2}[^\s\[\]]*/[^\s\[\]]*/[^\s\[\]]*")


def sanitize(text: str, ids: set[str] | None = None) -> str:
    t = unicodedata.normalize("NFC", str(text or ""))
    t = "".join(ch for ch in t if ch in "\n\t" or unicodedata.category(ch) not in ("Cc", "Cs", "Co", "Cn"))
    t = localpaths.scrub_local_paths(t, REMOVED)
    t = PATH_TAIL_RE.sub(REMOVED, t)
    for rx in (SECRET_RE, LOCAL_URL_RE, CARD_LINK_RE, UUID_RE, EMAIL_RE):
        t = rx.sub(REMOVED, t)
    for i in ids or ():
        if i and len(i) >= 8:
            t = re.sub(re.escape(i), REMOVED, t, flags=re.I)
    t = re.sub(r"(?:\[removed\][\s/\\.,:;-]*){2,}", REMOVED + " ", t)
    t = re.sub(r"[ \t]+", " ", t)
    t = re.sub(r"\n{3,}", "\n\n", t)
    return t.strip()


def md_text(md: str) -> str:
    out = []
    for line in (md or "").splitlines():
        s = line.rstrip()
        if re.match(r"^\s*```", s):
            continue
        s = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", r"\1 (\2)", s)
        s = re.sub(r"^\s*#{1,6}\s+", "", s)
        s = re.sub(r"^\s*[-*+]\s+", "• ", s)
        s = re.sub(r"(\*\*|__|`)", "", s)
        out.append(s)
    return re.sub(r"\n{3,}", "\n\n", "\n".join(out)).strip()


def public_url(u: str | None) -> str | None:
    if not u:
        return None
    try:
        p = urlsplit(u)
    except ValueError:
        return None
    host = (p.hostname or "").lower()
    if p.scheme not in ("http", "https") or not host or "." not in host or host.endswith((".local", ".internal", ".lan")) or host == "localhost":
        return None
    try:
        ip = ipaddress.ip_address(host)
        if not ip.is_global:
            return None
    except ValueError:
        pass
    if p.username or p.password:
        return None
    if sanitize(u) != u:
        return None
    return u


def slug(title: str) -> str:
    s = unicodedata.normalize("NFKD", title).encode("ascii", "ignore").decode()
    s = re.sub(r"[^A-Za-z0-9]+", "-", s).strip("-").lower()[:60].strip("-")
    return s or "idea"


def _paras(text: str) -> list[str]:
    return [p for p in re.split(r"\n\s*\n", text.strip()) if p.strip()]


def _is_only_removed(para: str) -> bool:
    lines = [l.strip() for l in para.splitlines() if l.strip()]
    body = [l for l in lines if not l.endswith(":")]
    return bool(body) and all(re.fullmatch(r"(•\s*)?\[removed\][\s.,;:]*", l) for l in body)


def _clean_lines(para: str) -> str:
    return "\n".join(l for l in para.splitlines() if not re.fullmatch(r"\s*(•\s*)?\[removed\][\s.,;:]*", l))


def split_section(body_md: str, ids: set[str]) -> tuple[str, str]:
    pub, res = [], []
    for p in _paras(sanitize(md_text(body_md), ids)):
        if _is_only_removed(p):
            continue
        p = _clean_lines(p).strip()
        if p:
            (res if RESEARCH_PARA.match(p) else pub).append(p)
    return "\n\n".join(pub), "\n\n".join(res)


def offered_media(card: dict) -> list[dict]:
    cv = card.get("cover") or {}
    cover_src = cv.get("source_path") if cv.get("kind") == "saved-image" else None
    frame_src = cv.get("source_path") if cv.get("kind") == "video-frame" else None
    out = []
    for a in card.get("assets") or []:
        ext = (a.get("ext") or Path(a.get("name") or "").suffix).lower()
        ext = ext if ext.startswith(".") else "." + ext
        kind = a.get("kind")
        if kind not in MEDIA_KINDS or ext not in MEDIA_KINDS[kind] or not a.get("abs"):
            continue
        if cover_src and Path(a["abs"]) == Path(cover_src):
            continue
        out.append({"id": a["id"], "kind": kind, "mime": MEDIA_KINDS[kind][ext], "size": a.get("size") or 0,
                    "label": f"{'Video' if kind == 'video' else 'Image'} {sum(1 for x in out if x['kind'] == kind) + 1}", "default": True, "abs": a["abs"],
                    "cover_source": bool(frame_src and kind == "video" and Path(a["abs"]) == Path(frame_src))})
    return out


def offered_notes(card: dict) -> list[dict]:
    out = []
    score_h = (card.get("score") or {}).get("heading")
    for i, s in enumerate(card.get("sections") or []):
        h = (s.get("heading") or "").strip()
        if not h or h == score_h or NOT_OFFERED.match(h):
            continue
        if md_text(s.get("body") or ""):
            public = bool(PUBLIC_DEFAULT.match(h))
            if public:
                pub, res = split_section(s.get("body") or "", set())
                if pub:
                    out.append({"index": i, "heading": h, "default": True})
                if res:
                    out.append({"index": RESEARCH_OFFSET + i, "heading": f"Research notes (from {h})", "default": False})
            else:
                out.append({"index": i, "heading": h, "default": False})
    return out


def build_payload(card: dict, opts: dict, ids: set[str], now: datetime | None = None, cover_file: bool = True) -> dict:
    o = {k: bool(opts.get(k, DEFAULTS[k])) for k in TOGGLES}
    now = now or datetime.now().astimezone()
    idea: dict = {"title": sanitize(card.get("title") or "Untitled idea", ids)[:MAX_TITLE] or "Untitled idea"}
    if o["summary"]:
        summ = opts.get("summary_text")
        summ = card.get("excerpt") or "" if summ is None else str(summ)
        summ = sanitize(summ, ids)[:MAX_SUMMARY].strip()
        if summ:
            idea["summary"] = summ
    if o["source"]:
        u = public_url(card.get("source_link"))
        if u:
            p = urlsplit(u)
            idea["source"] = {"url": u, "site": (p.hostname or "").removeprefix("www.")}
    if o["category"] and card.get("category"):
        idea["category"] = sanitize(card["category"].replace("-", " "), ids)
    if o["date"] and card.get("date"):
        idea["date"] = card["date"]
    if o["status"] and card.get("status") and card["status"] != "new":
        idea["status"] = sanitize(card["status"].replace("-", " "), ids)
    if o["tags"] and card.get("tags"):
        tags = [sanitize(t, ids)[:120] for t in card["tags"]]
        tags = [t for t in tags if t and t != REMOVED]
        if tags:
            idea["tags"] = tags
    sc = card.get("score") or {}
    if o["score"] and sc.get("total") is not None:
        num = lambda v: int(v) if isinstance(v, float) and v.is_integer() else v
        idea["score"] = {"total": num(sc["total"]), "max": num(sc.get("max"))}
    offered = offered_notes(card)
    allowed = {n["index"]: n["heading"] for n in offered}
    picked = opts.get("notes")
    if picked is None:
        picked = [n["index"] for n in offered if n["default"]]
    notes = []
    for i in picked or []:
        try:
            i = int(i)
        except (TypeError, ValueError):
            continue
        if i in allowed and not any(n["heading"] == allowed[i] for n in notes):
            if i >= RESEARCH_OFFSET:
                body = split_section(card["sections"][i - RESEARCH_OFFSET]["body"], ids)[1][:MAX_NOTE]
            elif PUBLIC_DEFAULT.match(card["sections"][i].get("heading") or ""):
                body = split_section(card["sections"][i]["body"], ids)[0][:MAX_NOTE]
            else:
                body = "\n\n".join(q for q in (_clean_lines(p).strip() for p in _paras(sanitize(md_text(card["sections"][i]["body"]), ids)) if not _is_only_removed(p)) if q)[:MAX_NOTE]
            if body:
                notes.append({"heading": sanitize(allowed[i], ids), "text": body})
    if notes:
        idea["notes"] = notes
        norm = lambda t: re.sub(r"[\W_]+", " ", t).strip().lower()
        if idea.get("summary") and opts.get("summary_text") in (None, card.get("excerpt") or "") and any(norm(n["text"]).startswith(norm(idea["summary"])) for n in notes):
            del idea["summary"]
    cover = None
    cv = card.get("cover")
    if o["cover"]:
        if cv and cover_file and cv.get("kind") in ("saved-image", "video-frame", "source-media"):
            cover = {"kind": cv["kind"], "described_as": {"saved-image": "Image saved with this idea",
                                                         "video-frame": "Frame from a video saved with this idea",
                                                         "source-media": "Preview image from the original source"}[cv["kind"]]}
            if cv["kind"] == "source-media":
                for k in ("source_url", "media_url"):
                    pu = public_url(cv.get(k))
                    if pu:
                        cover[k] = pu
        else:
            nc = card.get("no_cover") or {}
            cover = {"kind": "text-only", "described_as": nc.get("label") or "No source image"}
    mo = {m["id"]: m for m in offered_media(card)}
    want = opts.get("media")
    want = [m for m in mo] if want is None else [str(x) for x in want if str(x) in mo]
    media = [{k: mo[i][k] for k in ("id", "kind", "mime", "label", "size", "cover_source")} for i in mo if i in want]
    if media:
        payload_media = media
    else:
        payload_media = []
    base = slug(idea["title"])
    payload = {"schema": SCHEMA, "exported_at": now.isoformat(timespec="seconds"), "idea": idea}
    if cover:
        payload["cover"] = cover
    if payload_media:
        payload["media"] = payload_media
    payload["file"] = f"idea-{base}.html"
    return payload


_REG_NAMES = [
    "Arial.ttf", "arial.ttf", "Helvetica.ttc", "DejaVuSans.ttf", "NotoSans-Regular.ttf",
    "NotoSans[wdth,wght].ttf", "FreeSans.ttf", "LiberationSans-Regular.ttf",
    "segoeui.ttf", "SegoeUI.ttf", "Tahoma.ttf", "tahoma.ttf", "Calibri.ttf", "calibri.ttf",
]
_BOLD_NAMES = [
    "Arial Bold.ttf", "arialbd.ttf", "Arial-Bold.ttf", "DejaVuSans-Bold.ttf",
    "NotoSans-Bold.ttf", "FreeSansBold.ttf", "LiberationSans-Bold.ttf",
    "segoeuib.ttf", "SegoeUI-Bold.ttf", "tahomabd.ttf",
]
_FALL_NAMES = [
    "Arial Unicode.ttf", "Arial Unicode MS.ttf", "arialuni.ttf",
    "Hiragino Sans GB.ttc", "AppleSDGothicNeo.ttc", "Apple Symbols.ttf",
    "NotoSansCJK-Regular.ttc", "NotoSansCJK-Bold.ttc", "NotoSansCJKsc-Regular.otf",
    "NotoSans-Regular.ttf", "DejaVuSans.ttf", "seguisym.ttf", "seguiemj.ttf",
]
_EMOJI_NAMES = [
    ("Apple Color Emoji.ttc", 160), ("NotoColorEmoji.ttf", 109),
    ("Noto Color Emoji.ttf", 109), ("seguiemj.ttf", 109),
]
_cache: dict = {}


def font_dirs(platform: str | None = None, environ: dict | None = None, home: Path | None = None) -> list[Path]:
    plat = platform or sys.platform
    env = environ if environ is not None else os.environ
    home = Path(home) if home is not None else Path.home()
    dirs: list[Path] = []
    if plat == "darwin":
        dirs += [
            Path("/System/Library/Fonts/Supplemental"), Path("/System/Library/Fonts"),
            Path("/Library/Fonts"), home / "Library" / "Fonts",
        ]
    elif plat == "win32":
        windir = Path(env.get("WINDIR") or env.get("SystemRoot") or r"C:\Windows")
        dirs += [
            windir / "Fonts",
            home / "AppData" / "Local" / "Microsoft" / "Windows" / "Fonts",
        ]
    else:
        dirs += [
            Path("/usr/share/fonts"), Path("/usr/local/share/fonts"),
            Path("/usr/share/fonts/truetype"), Path("/usr/share/fonts/truetype/dejavu"),
            Path("/usr/share/fonts/truetype/noto"), Path("/usr/share/fonts/opentype/noto"),
            home / ".fonts", home / ".local" / "share" / "fonts",
        ]
    dirs += [
        Path("/System/Library/Fonts/Supplemental"), Path("/System/Library/Fonts"),
        Path("/Library/Fonts"), Path("/usr/share/fonts/truetype/dejavu"),
        Path("/usr/share/fonts/truetype/noto"), Path("/usr/share/fonts/opentype/noto"),
        Path(r"C:\Windows\Fonts"), Path("C:/Windows/Fonts"),
    ]
    out, seen = [], set()
    for d in dirs:
        try:
            r = d.resolve() if d.exists() else d
        except OSError:
            r = d
        key = str(r).replace("\\", "/").lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(d)
    return out


def _walk_fonts(dirs: list[Path]) -> dict[str, Path]:
    found: dict[str, Path] = {}
    for d in dirs:
        if not d.is_dir():
            continue
        try:
            iterator = d.rglob("*") if d.name.lower() in {"fonts", "share", "truetype", "opentype"} or "fonts" in str(d).lower() else d.iterdir()
        except OSError:
            continue
        try:
            for f in iterator:
                if not f.is_file():
                    continue
                if f.suffix.lower() not in {".ttf", ".ttc", ".otf"}:
                    continue
                found.setdefault(f.name, f)
        except OSError:
            continue
    return found


def _pick(names, catalog: dict[str, Path], extras: list[str] | None = None) -> list[str]:
    out, seen = [], set()
    for raw in list(extras or []) + list(names):
        p = Path(raw)
        candidates = []
        if p.is_absolute() or (len(raw) > 2 and raw[1] == ":"):
            candidates.append(p)
        if p.name in catalog:
            candidates.append(catalog[p.name])
        lower = p.name.lower()
        for k, v in catalog.items():
            if k.lower() == lower:
                candidates.append(v)
        for c in candidates:
            s = str(c)
            if s not in seen and c.is_file():
                seen.add(s)
                out.append(s)
    return out


_fonts_discovered: dict | None = None


def discovered_fonts(platform: str | None = None, environ: dict | None = None, home: Path | None = None, force: bool = False) -> dict:
    global _fonts_discovered
    use_cache = platform is None and environ is None and home is None and not force
    if use_cache and _fonts_discovered is not None:
        return _fonts_discovered
    dirs = font_dirs(platform, environ, home)
    catalog = _walk_fonts([d for d in dirs if d.is_dir()])
    legacy_reg = [
        "/System/Library/Fonts/Supplemental/Arial.ttf", "/System/Library/Fonts/Helvetica.ttc",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/Library/Fonts/Arial.ttf",
        r"C:\Windows\Fonts\arial.ttf", r"C:\Windows\Fonts\segoeui.ttf",
    ]
    legacy_bold = [
        "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        r"C:\Windows\Fonts\arialbd.ttf", r"C:\Windows\Fonts\segoeuib.ttf",
    ]
    legacy_fall = [
        "/System/Library/Fonts/Supplemental/Arial Unicode.ttf", "/System/Library/Fonts/Hiragino Sans GB.ttc",
        "/System/Library/Fonts/AppleSDGothicNeo.ttc", "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/System/Library/Fonts/Apple Symbols.ttf", r"C:\Windows\Fonts\arialuni.ttf", r"C:\Windows\Fonts\seguisym.ttf",
    ]
    legacy_emoji = [
        "/System/Library/Fonts/Apple Color Emoji.ttc",
        "/usr/share/fonts/truetype/noto/NotoColorEmoji.ttf",
        r"C:\Windows\Fonts\seguiemj.ttf",
    ]
    regular = _pick(_REG_NAMES, catalog, legacy_reg)
    bold = _pick(_BOLD_NAMES, catalog, legacy_bold)
    fallback = _pick(_FALL_NAMES, catalog, legacy_fall)
    emoji = []
    for name, nominal in _EMOJI_NAMES:
        for path in _pick([name], catalog, [p for p in legacy_emoji if Path(p).name.lower() == name.lower() or Path(p).name == name]):
            emoji.append((path, nominal))
    notes = ""
    if not regular:
        notes = "no preferred sans font found in OS font folders"
    result = {"regular": regular, "bold": bold, "fallback": fallback, "emoji": emoji, "notes": notes, "dirs": [str(d) for d in dirs]}
    if use_cache:
        _fonts_discovered = result
    return result


def _font_lists() -> tuple[list[str], list[str], list[str], list[tuple[str, int]]]:
    d = discovered_fonts()
    return d["regular"], d["bold"], d["fallback"], d["emoji"]


def _load(path, size):
    k = (path, size)
    if k not in _cache:
        try:
            _cache[k] = ImageFont.truetype(path, size)
        except OSError:
            _cache[k] = None
    return _cache[k]


class Fonts:
    def __init__(self, size: int, bold: bool = False):
        self.size = size
        regular, bold_list, fallback, emoji_list = _font_lists()
        chain = [p for p in ((bold_list if bold else []) + regular + fallback) if Path(p).exists()]
        self.chain = [f for f in (_load(p, size) for p in dict.fromkeys(chain)) if f]
        if not self.chain:
            self.chain = [ImageFont.load_default(size)]
        self.emoji = next(((f, n) for f, n in ((_load(p, n), n) for p, n in emoji_list if Path(p).exists()) if f), None)
        self._has: dict = {}

    def _supports(self, f, ch) -> bool:
        k = (id(f), ch)
        if k not in self._has:
            try:
                nd = f.getmask("\U0010FFFD")
                m = f.getmask(ch)
                self._has[k] = m.size != nd.size or bytes(m) != bytes(nd)
            except Exception:
                self._has[k] = False
        return self._has[k]

    def font_for(self, ch):
        if ch.isspace() or unicodedata.category(ch) in ("Mn", "Me", "Cf"):
            return self.chain[0]
        for f in self.chain:
            if self._supports(f, ch):
                return f
        if self.emoji:
            f, _ = self.emoji
            try:
                if f.getbbox(ch, embedded_color=True)[2] > 0 and self._supports(f, ch):
                    return "emoji"
            except Exception:
                pass
        return None

    def runs(self, text):
        out = []
        for ch in text:
            if ch in "\u200d\ufe0f\ufe0e":
                continue
            f = self.font_for(ch)
            if out and out[-1][1] is f:
                out[-1][0] += ch
            else:
                out.append([ch, f])
        return out

    def width(self, text) -> float:
        w = 0.0
        for t, f in self.runs(text):
            if f == "emoji":
                w += len(t) * self.size * 1.15
            elif f is not None:
                w += f.getlength(t)
        return w


def wrap(text: str, fonts: Fonts, maxw: int) -> list[str]:
    lines = []
    for para in text.split("\n"):
        if not para.strip():
            lines.append("")
            continue
        cur = ""
        for word in re.split(r"(\s+)", para):
            if not word:
                continue
            cand = cur + word
            if fonts.width(cand.rstrip()) <= maxw:
                cur = cand
                continue
            if cur.strip():
                lines.append(cur.rstrip())
            cur = word.lstrip()
            while fonts.width(cur) > maxw:
                i = 1
                while i < len(cur) and fonts.width(cur[: i + 1]) <= maxw:
                    i += 1
                lines.append(cur[:i])
                cur = cur[i:]
        if cur.strip():
            lines.append(cur.rstrip())
    return lines


BG, CARD, LINE, TEXT, MUTED, FAINT, CHIP = (17, 17, 19), (24, 24, 27), (52, 52, 58), (243, 242, 238), (163, 163, 169), (118, 118, 125), (40, 40, 45)


class Painter:
    def __init__(self):
        self.ops, self.missing = [], 0

    def text(self, xy, s, fonts, fill):
        self.ops.append(("text", xy, s, fonts, fill))

    def run(self, img):
        d = ImageDraw.Draw(img)
        for op in self.ops:
            kind = op[0]
            if kind == "text":
                _, (x, y), s, fonts, fill = op
                for t, f in fonts.runs(s):
                    if f is None:
                        self.missing += sum(1 for c in t if not c.isspace())
                        continue
                    if f == "emoji":
                        ef, n = fonts.emoji
                        for ch in t:
                            g = Image.new("RGBA", (int(n * 1.4), int(n * 1.4)), (0, 0, 0, 0))
                            ImageDraw.Draw(g).text((0, 0), ch, font=ef, embedded_color=True)
                            bb = g.getbbox()
                            if bb:
                                g = g.crop(bb)
                                h = int(fonts.size * 1.05)
                                g = g.resize((max(1, int(g.width * h / g.height)), h), Image.LANCZOS)
                                img.paste(g, (int(x), int(y + fonts.size * 0.05)), g)
                            x += fonts.size * 1.15
                        continue
                    d.text((x, y), t, font=f, fill=fill)
                    x += f.getlength(t)
            else:
                op[1](img, d)


def _cover_fit(im: Image.Image, w: int, h: int) -> Image.Image:
    im = im.convert("RGB")
    s = max(w / im.width, h / im.height)
    nw, nh = max(w, round(im.width * s)), max(h, round(im.height * s))
    im = im.resize((nw, nh), Image.LANCZOS)
    left = (nw - w) // 2
    top = int((nh - h) * (0.12 if im.height > im.width else 0.5))
    return im.crop((left, top, left + w, top + h))


def render_png(payload: dict, cover_path: Path | None) -> tuple[bytes, dict]:
    W, M, P = 1200, 40, 56
    cw = W - 2 * M
    tw = cw - 2 * P
    idea, cover = payload["idea"], payload.get("cover")
    pt = Painter()
    y = M
    cover_h = 0
    if cover and cover["kind"] != "text-only" and cover_path and Path(cover_path).is_file():
        cover_h = round(cw * 2 / 3)
        src = Image.open(cover_path)
        def _paste(img, d, y0=y, src=src, h=cover_h):
            img.paste(_cover_fit(src, cw, h), (M, y0))
        pt.ops.append(("fn", _paste))
        y += cover_h
    elif cover:
        f_l, f_d = Fonts(22), Fonts(26)
        label = (cover.get("described_as") or "No source image").upper()
        detail = "Source: " + idea["source"]["site"] if idea.get("source") else "No source image"
        dl = wrap(detail, f_d, tw)
        cover_h = 28 + 40 + 22 + len(dl) * 38 + 26
        def _bg(img, d, y0=y, h=cover_h):
            g = Image.linear_gradient("L").resize((cw, h))
            base = Image.new("RGB", (cw, h), (38, 38, 43)); dark = Image.new("RGB", (cw, h), (28, 28, 32))
            img.paste(Image.composite(dark, base, g), (M, y0))
            lw = f_l.width(label) + 36
            d.rounded_rectangle((M + P, y0 + 28, M + P + lw, y0 + 28 + 40), 20, outline=(70, 70, 78), width=2)
            d.line((M, y0 + h - 1, M + cw, y0 + h - 1), fill=LINE, width=2)
        pt.ops.append(("fn", _bg))
        pt.text((M + P + 18, y + 28 + 8), label, f_l, MUTED)
        yy = y + 28 + 40 + 22
        for ln in dl:
            pt.text((M + P, yy), ln, f_d, FAINT); yy += 38
        y += cover_h
    y += 34
    kick = " · ".join(x for x in (idea.get("category", "").upper(), _fmt_date(idea.get("date"))) if x)
    if kick:
        pt.text((M + P, y), kick, Fonts(22), FAINT); y += 40
    f_title = Fonts(46, True)
    for ln in wrap(idea["title"], f_title, tw):
        pt.text((M + P, y), ln, f_title, TEXT); y += 58
    y += 18
    if idea.get("summary"):
        f_s = Fonts(28)
        for ln in wrap(idea["summary"], f_s, tw):
            if ln:
                pt.text((M + P, y), ln, f_s, MUTED)
            y += 42
        y += 8
    meta = []
    if idea.get("status"):
        meta.append("● " + idea["status"].title())
    if idea.get("score"):
        meta.append(f"Score {idea['score']['total']}/{idea['score']['max']}")
    if meta:
        f_m = Fonts(24)
        for ln in wrap("     ".join(meta), f_m, tw):
            pt.text((M + P, y), ln, f_m, MUTED); y += 36
        y += 6
    if idea.get("tags"):
        f_c = Fonts(22); x = M + P; row_y = y
        for t in idea["tags"]:
            for part in wrap(t, f_c, tw - 32) or [t]:
                w = f_c.width(part) + 32
                if x + w > M + P + tw and x > M + P:
                    x = M + P; row_y += 50
                def _chip(img, d, box=(x, row_y, x + w, row_y + 40)):
                    d.rounded_rectangle(box, 20, outline=(70, 70, 78), width=2, fill=CHIP)
                pt.ops.append(("fn", _chip))
                pt.text((x + 16, row_y + 7), part, f_c, MUTED)
                x += w + 10
        y = row_y + 58
    if idea.get("source"):
        f_src = Fonts(24)
        shown = idea["source"]["url"].split("://", 1)[-1]
        for i, ln in enumerate(wrap("Source: " + shown, f_src, tw)):
            pt.text((M + P, y), ln, f_src, (190, 210, 245)); y += 36
        y += 6
    for n in idea.get("notes") or []:
        y += 14
        def _rule(img, d, yy=y):
            d.line((M + P, yy, M + P + tw, yy), fill=LINE, width=2)
        pt.ops.append(("fn", _rule)); y += 22
        f_h, f_n = Fonts(22, True), Fonts(26)
        for ln in wrap(n["heading"].upper(), f_h, tw):
            pt.text((M + P, y), ln, f_h, FAINT); y += 34
        y += 4
        for ln in wrap(n["text"], f_n, tw):
            if ln:
                pt.text((M + P, y), ln, f_n, TEXT)
            y += 38
    if cover and cover["kind"] != "text-only":
        y += 10
        f_p = Fonts(20)
        cap = "Cover: " + cover["described_as"].lower()
        if cover.get("source_url"):
            cap += " · " + cover["source_url"].split("://", 1)[-1]
        for ln in wrap(cap, f_p, tw):
            pt.text((M + P, y), ln, f_p, FAINT); y += 30
    y += P - 10
    H = y + M
    img = Image.new("RGB", (W, H), BG)
    mask = Image.new("L", (W, H), 0)
    ImageDraw.Draw(mask).rounded_rectangle((M, M, M + cw, H - M), 28, fill=255)
    card_layer = Image.new("RGB", (W, H), CARD)
    pt.run(card_layer)
    img.paste(card_layer, (0, 0), mask)
    ImageDraw.Draw(img).rounded_rectangle((M, M, M + cw, H - M), 28, outline=LINE, width=2)
    buf = io.BytesIO()
    img.save(buf, "PNG", optimize=True)
    return buf.getvalue(), {"width": W, "height": H, "missing_glyphs": pt.missing}


def _fmt_date(iso):
    if not iso:
        return ""
    try:
        return datetime.strptime(iso, "%Y-%m-%d").strftime("%b %-d, %Y").upper()
    except ValueError:
        return ""


class ShareError(Exception):
    pass


def _cleaned_file(src: Path, mime_hint: str | None = None, label: str = "A selected file") -> tuple[bytes, str]:
    import media_clean
    src = Path(src)
    try:
        with open(src, "rb") as f:
            head = f.read(64)
    except OSError:
        raise ShareError(f"{label} couldn't be read, so the card was not made.") from None
    kind = media_clean.sniff(head) or mime_hint
    if not kind:
        raise ShareError(f"{label} isn't a shareable image or video. Untick it to share the rest.")
    try:
        cp = media_clean.cleaned_copy(src, kind)
    except media_clean.Refused as r:
        raise ShareError(f"{label}: {str(r).rstrip('.')}. Untick it to share the rest.") from None
    try:
        return cp.read_bytes(), media_clean.output_type(kind)
    finally:
        if Path(cp) != src:
            Path(cp).unlink(missing_ok=True)


def export(card: dict, opts: dict, ids: set[str], cover_path: Path | None) -> dict:
    import card_html
    has = bool(cover_path and Path(cover_path).is_file())
    payload = build_payload(card, opts, ids, cover_file=has)
    refused = []
    cover_bytes = None
    if has and payload.get("cover", {}).get("kind") not in (None, "text-only"):
        try:
            cover_bytes, _ = _cleaned_file(Path(cover_path), label="The cover image")
        except ShareError as e:
            refused.append({"id": "cover", "label": "The cover image", "error": str(e)})
            cover_bytes = None
    paths = {m["id"]: m["abs"] for m in offered_media(card)}
    media = []
    for m in payload.get("media") or []:
        src = paths.get(m["id"])
        if not src or not Path(src).is_file():
            continue
        try:
            data, mime = _cleaned_file(Path(src), m.get("mime"), label=m.get("label") or "A selected file")
        except ShareError as e:
            refused.append({"id": m["id"], "label": m.get("label") or "A selected file", "error": str(e)})
            continue
        kind = "video" if mime.startswith("video/") else "image"
        media.append({**m, "bytes": data, "mime": mime, "kind": kind})
    payload["media"] = [{k: v for k, v in m.items() if k != "bytes"} for m in media]
    doc = card_html.render_html(payload, cover_bytes, media)
    return {"html": doc, "payload": payload, "filename": payload["file"], "bytes": len(doc.encode("utf-8")),
            "included": sorted(payload["idea"]) + (["cover"] if cover_bytes else []) + [m["label"] for m in payload["media"]],
            "refused": refused, "sent": False}
