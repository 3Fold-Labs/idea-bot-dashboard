"""Render a shared idea as one self-contained HTML file."""
from __future__ import annotations

import base64
import html
import re
from datetime import datetime

import share

URL_RX = re.compile(r"https?://[^\s<>()\[\]{}\"'`]+", re.I)
CSP = "default-src 'none'; img-src data:; media-src data:; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'"
STATUS_COLORS = {"new": "#c79bff", "active": "#5fcf8a", "exploring": "#7fb2ff", "parked": "#9a9aa2", "later": "#e9b86a", "kill": "#ef7f7f", "killed": "#ef7f7f"}

CSS = """
:root{color-scheme:dark}
*{box-sizing:border-box}
html,body{margin:0;background:#0c0c0e;color:#f3f2ee;font:16px/1.6 -apple-system,BlinkMacSystemFont,"SF Pro Text","Inter","Segoe UI",Roboto,Helvetica,Arial,sans-serif;-webkit-font-smoothing:antialiased;-webkit-text-size-adjust:100%}
body{min-height:100vh;padding:clamp(12px,4vw,48px) clamp(10px,3vw,24px)}
.card{max-width:600px;margin:0 auto;background:#18181b;border:1px solid #2b2b30;border-radius:22px;overflow:hidden;box-shadow:0 24px 60px rgba(0,0,0,.55),0 0 0 6px #141417,0 0 0 7px #2b2b30}
.cover{display:block;aspect-ratio:3/2;background:#232326;overflow:hidden;border-bottom:1px solid #2b2b30}
.cover img{display:block;width:100%;height:100%;object-fit:cover} .cover.video{aspect-ratio:auto;background:#000} .cover.video video{display:block;width:100%;max-height:80vh;background:#000}
.cover.text{aspect-ratio:auto;padding:22px 26px;background:linear-gradient(180deg,#26262b,#1c1c20)}
.badge{display:inline-block;border:1px solid #46464e;border-radius:999px;padding:3px 12px;font-size:12.5px;letter-spacing:.06em;text-transform:uppercase;color:#a3a3a9}
.media{display:grid;gap:12px;margin:0 0 18px}
.media figure{margin:0}
.media video,.media img{display:block;width:100%;max-height:70vh;border-radius:12px;background:#000;border:1px solid #2b2b30}
.media figcaption{margin-top:4px;font-size:12.5px;color:#76767d}
.body{padding:22px clamp(18px,5vw,30px) 26px}
.kicker{margin:0 0 6px;font-size:12.5px;letter-spacing:.08em;text-transform:uppercase;color:#76767d}
h1{margin:0 0 12px;font-size:clamp(24px,6vw,32px);line-height:1.18;letter-spacing:-.015em;font-weight:700;overflow-wrap:anywhere}
.summary{margin:0 0 16px;color:#cfcfd4;font-size:17px;overflow-wrap:anywhere}
.meta{display:flex;flex-wrap:wrap;gap:8px 14px;align-items:center;margin:0 0 14px;font-size:14px;color:#a3a3a9}
.status{display:inline-flex;align-items:center;gap:7px;text-transform:capitalize}
.status i{width:9px;height:9px;border-radius:50%;background:var(--c,#9a9aa2);display:inline-block}
.score{border:1px solid #3a3a40;border-radius:8px;padding:1px 9px;color:#f3f2ee;font-weight:600}
.tags{display:flex;flex-wrap:wrap;gap:8px;margin:0 0 16px;padding:0;list-style:none}
.tags li{border:1px solid #3a3a40;background:#202024;border-radius:999px;padding:3px 12px;font-size:13.5px;color:#cfcfd4;overflow-wrap:anywhere}
.source{display:flex;gap:10px;align-items:center;margin:4px 0 4px;padding:12px 14px;border:1px solid #3a3a40;border-radius:12px;background:#202024;text-decoration:none;color:#f3f2ee}
.source:hover{border-color:#55555c}
.source b{font-weight:600;white-space:nowrap}
.source span{color:#a3a3a9;font-size:13.5px;overflow-wrap:anywhere;min-width:0}
section{border-top:1px solid #2b2b30;margin-top:18px;padding-top:14px}
h2{margin:0 0 8px;font-size:12.5px;letter-spacing:.08em;text-transform:uppercase;color:#a3a3a9;font-weight:700}
section p{margin:0 0 10px;overflow-wrap:anywhere}
section ul{margin:0 0 10px;padding-left:20px}
section li{margin:0 0 4px;overflow-wrap:anywhere}
a{color:#9cc1ff;text-underline-offset:3px}
.foot{display:flex;justify-content:space-between;gap:10px;flex-wrap:wrap;margin-top:20px;padding-top:12px;border-top:1px solid #2b2b30;font-size:12.5px;color:#76767d}
@media print{html,body{background:#fff}body{padding:0}.card{box-shadow:none;border-color:#ccc;max-width:none;background:#fff;color:#111}.summary,section li,section p{color:#222}.source,.tags li{background:#fff}}
"""


def _e(s) -> str:
    return html.escape(str(s or ""), quote=True)


def _linkify(text: str) -> str:
    out, last = [], 0
    for m in URL_RX.finditer(text):
        raw = m.group(0).rstrip(".,;:!?")
        end = m.start() + len(raw)
        out.append(_e(text[last:m.start()]))
        u = share.public_url(raw)
        out.append(f'<a href="{_e(u)}" rel="noopener noreferrer nofollow" target="_blank">{_e(raw)}</a>' if u else _e(raw))
        last = end
    out.append(_e(text[last:]))
    return "".join(out)


def _blocks(text: str) -> str:
    parts = []
    for para in re.split(r"\n\s*\n", text.strip()):
        lines = [l.strip() for l in para.splitlines() if l.strip()]
        if not lines:
            continue
        if all(l.startswith("• ") for l in lines):
            parts.append("<ul>" + "".join(f"<li>{_linkify(l[2:])}</li>" for l in lines) + "</ul>")
        else:
            parts.append("<p>" + "<br>".join(_linkify(l) for l in lines) + "</p>")
    return "".join(parts)


def _fmt_date(iso: str | None) -> str:
    try:
        d = datetime.strptime(iso or "", "%Y-%m-%d")
        return f"{d:%b} {d.day}, {d.year}"
    except ValueError:
        return ""


def _img_mime(b: bytes) -> str | None:
    if b[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if b[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if b[:4] == b"RIFF" and b[8:12] == b"WEBP":
        return "image/webp"
    return None


def hero_video(media: list[dict]) -> dict | None:
    vids = [m for m in media or [] if m.get("kind") == "video"]
    return next((m for m in vids if m.get("cover_source")), None) or min(vids, key=lambda m: m["id"], default=None)


def render_html(payload: dict, cover_bytes: bytes | None, media: list[dict] | None = None, *, src=None,
                cover_src: str | None = None, head: str = "", csp: str = CSP) -> str:
    idea, cover = payload["idea"], payload.get("cover")
    title = idea["title"]
    out = ['<!doctype html><html lang="en"><head><meta charset="utf-8">',
           f'<meta http-equiv="Content-Security-Policy" content="{csp}">', head,
           '<meta name="referrer" content="no-referrer">',
           '<meta name="viewport" content="width=device-width,initial-scale=1">',
           f"<title>{_e(title)}</title><style>{CSS}</style></head><body>",
           '<article class="card">']
    mime = _img_mime(cover_bytes) if cover_bytes else None
    media = list(media or [])
    uri = src or (lambda m: f"data:{m['mime']};base64,{base64.b64encode(m['bytes']).decode()}")
    cov = cover_src or (f"data:{mime};base64,{base64.b64encode(cover_bytes).decode()}" if mime else "")
    lead = hero_video(media)
    if lead:
        media.remove(lead)
        poster = f' poster="{_e(cov)}"' if mime else ""
        out.append(f'<div class="cover video"><video controls playsinline preload="metadata"{poster} src="{_e(uri(lead))}"></video></div>')
    elif cover and cover.get("kind") != "text-only" and mime:
        alt = cover.get("described_as") or "Cover image"
        out.append(f'<div class="cover"><img alt="{_e(alt)}" src="{_e(cov)}"></div>')
    elif cover:
        out.append(f'<div class="cover text"><span class="badge">{_e(cover.get("described_as") or "No source image")}</span></div>')
    out.append('<div class="body">')
    kick = " · ".join(x for x in (idea.get("category", ""), _fmt_date(idea.get("date"))) if x)
    if kick:
        out.append(f'<p class="kicker">{_e(kick)}</p>')
    out.append(f"<h1>{_e(title)}</h1>")
    if media:
        out.append('<div class="media">')
        for m in media:
            if m["kind"] == "video":
                out.append(f'<figure><video controls playsinline preload="metadata" src="{_e(uri(m))}"></video><figcaption>{_e(m["label"])}</figcaption></figure>')
            else:
                out.append(f'<figure><img alt="{_e(m["label"])}" src="{_e(uri(m))}"><figcaption>{_e(m["label"])}</figcaption></figure>')
        out.append("</div>")
    if idea.get("summary"):
        out.append(f'<p class="summary">{_linkify(idea["summary"])}</p>')
    meta = []
    if idea.get("status"):
        c = STATUS_COLORS.get(idea["status"].lower().split()[0], "#9a9aa2")
        meta.append(f'<span class="status" style="--c:{c}"><i></i>{_e(idea["status"])}</span>')
    if idea.get("score"):
        s = idea["score"]
        meta.append(f'<span class="score">Score {_e(s["total"])}{"/" + _e(s["max"]) if s.get("max") is not None else ""}</span>')
    if meta:
        out.append('<div class="meta">' + "".join(meta) + "</div>")
    if idea.get("tags"):
        out.append('<ul class="tags">' + "".join(f"<li>{_e(t)}</li>" for t in idea["tags"]) + "</ul>")
    src = idea.get("source")
    if src and share.public_url(src.get("url")):
        out.append(f'<a class="source" href="{_e(src["url"])}" rel="noopener noreferrer nofollow" target="_blank">'
                   f'<b>Open source ↗</b><span>{_e(src["url"].split("://", 1)[-1])}</span></a>')
    for n in idea.get("notes") or []:
        out.append(f'<section><h2>{_e(n["heading"])}</h2>{_blocks(n["text"])}</section>')
    out.append('<div class="foot"><span>Shared idea card</span></div>')
    out.append("</div></article></body></html>\n")
    return "".join(out)
