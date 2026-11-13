"""Client for an optional card-link service."""
from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

import media_clean
import share

CONFIG, CRED, LOG = "share-service.json", "share-credential.json", "share-links.json"
_lock = threading.Lock()
TIMEOUT = 30


class LinkError(Exception):
    pass


def base_url(app_dir: Path) -> str | None:
    try:
        c = json.loads((Path(app_dir) / CONFIG).read_text("utf-8"))
    except (OSError, ValueError):
        return None
    u = str((c or {}).get("base_url") or "").rstrip("/")
    if re.fullmatch(r"https://[A-Za-z0-9.-]+\.[A-Za-z]{2,}(?::\d+)?(?:/[\w./~-]*)?", u):
        return u
    if c.get("dev_loopback") is True and re.fullmatch(r"http://127\.0\.0\.1:\d+", u):
        return u
    return None


def _write_private(p: Path, obj: dict):
    fd, tmp = tempfile.mkstemp(dir=p.parent, prefix=".cred-")
    try:
        os.fchmod(fd, 0o600)
    except (AttributeError, OSError):
        pass
    with os.fdopen(fd, "w") as f:
        json.dump(obj, f)
        f.flush(); os.fsync(f.fileno())
    os.replace(tmp, p)


def _cred(app_dir: Path, base: str) -> dict:
    p = Path(app_dir) / CRED
    try:
        c = json.loads(p.read_text("utf-8"))
        if c.get("service") == base and re.fullmatch(r"[A-Za-z0-9_-]{43,128}", c.get("owner_key") or ""):
            return c
    except (OSError, ValueError, AttributeError):
        pass
    c = {"service": base, "owner_key": secrets.token_urlsafe(32), "owner_id": None}
    _write_private(p, c)
    return c


def status(app_dir: Path) -> dict:
    b = base_url(app_dir)
    if not b:
        return {"available": False, "why": "Link sharing needs a sharing service, and none is set up."}
    try:
        c = json.loads((Path(app_dir) / CRED).read_text("utf-8"))
        enrolled = c.get("service") == b and bool(c.get("owner_id"))
    except (OSError, ValueError, AttributeError):
        enrolled = False
    return {"available": True, "enrolled": enrolled, "service": b.split("://", 1)[1].split("/", 1)[0], "why": ""}


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


_open = urllib.request.build_opener(_NoRedirect).open


def _call(method: str, url: str, key: str | None = None, body=None, ctype: str = "application/json", length: int | None = None, opener=None):
    h = {"User-Agent": "ideas-dashboard/0.1.1"}
    if key:
        h["Authorization"] = "Bearer " + key
    data = body
    if isinstance(body, (dict, list)):
        data = json.dumps(body).encode()
    if data is not None:
        h["Content-Type"] = ctype
        if length is not None:
            h["Content-Length"] = str(length)
    rq = urllib.request.Request(url, data=data, headers=h, method=method)
    try:
        with (opener or _open)(rq, timeout=TIMEOUT) as r:
            raw = r.read()
            return r.status, (json.loads(raw) if r.headers.get("Content-Type", "").startswith("application/json") else raw)
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read() or b"{}")
        except ValueError:
            return e.code, {}
    except (urllib.error.URLError, OSError) as e:
        raise LinkError("Couldn't reach the sharing service. Check the internet connection and try again.") from None


def ensure_owner(app_dir: Path, opener=None) -> dict:
    b = base_url(app_dir)
    if not b:
        raise LinkError("No sharing service is set up.")
    with _lock:
        c = _cred(app_dir, b)
        if c.get("owner_id"):
            return c
        st, res = _call("POST", b + "/v1/owners", c["owner_key"], {}, opener=opener)
        if st in (200, 201) and isinstance(res, dict) and re.fullmatch(r"[a-z2-7]{26}", res.get("owner_id") or ""):
            c = {**c, "owner_id": res["owner_id"]}
            _write_private(Path(app_dir) / CRED, c)
            return c
        raise LinkError((res or {}).get("error") if isinstance(res, dict) and res.get("error") else f"The sharing service refused to set up this computer ({st}).")


def enroll_in_background(app_dir: Path, delays=(0, 10, 60, 300, 1800)):
    if not base_url(app_dir):
        return None

    def run():
        for d in delays:
            time.sleep(d)
            try:
                ensure_owner(app_dir)
                return
            except LinkError:
                continue
    t = threading.Thread(target=run, daemon=True, name="share-enroll")
    t.start()
    return t


def idem_key(payload: dict, blob_shas: list[str]) -> str:
    p = {k: v for k, v in payload.items() if k not in ("exported_at", "file")}
    return hashlib.sha256(json.dumps({"p": p, "b": blob_shas}, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def selection_key(card: dict, opts: dict, ids: set[str], cover_path: Path | None) -> str:
    has = bool(cover_path and Path(cover_path).is_file())
    p = {k: v for k, v in share.build_payload(card, opts, ids, cover_file=has).items() if k not in ("exported_at", "file")}
    paths = {m["id"]: m["abs"] for m in share.offered_media(card)}
    files = []
    for f in [paths.get(m["id"]) for m in p.get("media") or []] + ([str(cover_path)] if has and p.get("cover") else []):
        try:
            st = os.stat(f)
            files.append([st.st_size, st.st_mtime_ns])
        except (OSError, TypeError):
            files.append(None)
    return hashlib.sha256(json.dumps({"card": card.get("id"), "p": p, "f": files}, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()


def _sha(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for ch in iter(lambda: f.read(1 << 20), b""):
            h.update(ch)
    return h.hexdigest()


def prepare(card: dict, opts: dict, ids: set[str], cover_path: Path | None, tmpdir: Path) -> dict:
    has = bool(cover_path and Path(cover_path).is_file())
    payload = share.build_payload(card, opts, ids, cover_file=has)
    paths = {m["id"]: m["abs"] for m in share.offered_media(card)}
    files, media = [], []
    cover = payload.get("cover")
    svc_cover = None
    if cover:
        svc_cover = {"kind": cover["kind"], "described_as": cover.get("described_as") or ""}
        if has and cover["kind"] != "text-only":
            with open(cover_path, "rb") as f:
                cm = media_clean.sniff(f.read(64))
            if cm in ("image/jpeg", "image/png", "image/webp"):
                cp = media_clean.cleaned_copy(Path(cover_path), cm, tmpdir)
                files.append((cp, cm)); svc_cover["blob"] = _sha(cp)
    for m in sorted(payload.get("media") or [], key=lambda m: m["id"]):
        src = Path(paths[m["id"]])
        try:
            with open(src, "rb") as f:
                real = media_clean.sniff(f.read(64))
        except OSError:
            raise LinkError(f"{m['label']} couldn't be read, so no link was made.") from None
        try:
            cp = media_clean.cleaned_copy(src, real or m["mime"], tmpdir)
        except media_clean.Refused as r:
            raise LinkError(f"{m['label']}: {r} Untick it to share the rest.") from None
        out = media_clean.output_type(real)
        files.append((cp, out))
        media.append({"blob": _sha(cp), "kind": "video" if out.startswith("video/") else "image", "mime": out,
                      "label": m["label"], "cover_source": bool(m.get("cover_source"))})
    svc = {"idea": payload["idea"], "media": media, **({"cover": svc_cover} if svc_cover else {})}
    return {"payload": svc, "files": files, "idem": idem_key(svc, [m["blob"] for m in media] + ([svc_cover["blob"]] if svc_cover and svc_cover.get("blob") else []))}


def _log(app_dir: Path) -> dict:
    try:
        d = json.loads((Path(app_dir) / LOG).read_text("utf-8"))
        return d if isinstance(d, dict) and isinstance(d.get("links"), list) else {"links": []}
    except (OSError, ValueError):
        return {"links": []}


def _write_log(app_dir: Path, d: dict):
    p = Path(app_dir) / LOG
    fd, tmp = tempfile.mkstemp(dir=p.parent, prefix=".links-")
    with os.fdopen(fd, "w") as f:
        json.dump(d, f, indent=1)
    os.replace(tmp, p)


def _refused(mime: str, res, st: int) -> str:
    why = ((res or {}).get("error") if isinstance(res, dict) else None) or f"upload refused ({st})"
    what = "A video" if mime.startswith("video/") else "An image"
    return f"{what} wasn't accepted: {why.rstrip('.')}. No link was made."


def create_link(card: dict, opts: dict, ids: set[str], cover_path: Path | None, app_dir: Path, opener=None, verify=True) -> dict:
    c = ensure_owner(app_dir, opener)
    sel = selection_key(card, opts, ids, cover_path)
    for attempt in (1, 2):
        try:
            res, prep = _upload_and_create(card, opts, ids, cover_path, c, opener)
            break
        except _Retry:
            if attempt == 2:
                raise LinkError("A file was removed while the link was being made (an earlier link was deleted at the same moment); press Share again.") from None
    b = c["service"]
    if verify:
        vs, page = _call("GET", res["url"], opener=opener)
        if vs != 200 or not isinstance(page, bytes) or b'property="og:title"' not in page:
            raise LinkError("The link was made but didn't open yet; try Share again in a moment.")
    with _lock:
        log = _log(app_dir)
        old = next((x for x in log["links"] if x["id"] == res["id"]), None)
        if old:
            old["sel"] = sel; old["card_id"] = card["id"]
        else:
            log["links"].append({"id": res["id"], "url": res["url"], "card_id": card["id"], "title": prep["payload"]["idea"]["title"], "sel": sel,
                                 "created": datetime.now(timezone.utc).isoformat(timespec="seconds")})
        _write_log(app_dir, log)
    return {"id": res["id"], "url": res["url"], "reused": bool(res.get("reused")), "title": prep["payload"]["idea"]["title"],
            "has_image": bool(prep["payload"].get("cover", {}).get("blob") or any(m["kind"] == "image" for m in prep["payload"]["media"]))}


class _Retry(Exception):
    pass


def _upload_and_create(card, opts, ids, cover_path, c, opener):
    b, key = c["service"], c["owner_key"]
    with tempfile.TemporaryDirectory(prefix="ideas-share-") as td:
        prep = prepare(card, opts, ids, cover_path, Path(td))
        for fp, mime in prep["files"]:
            sha, size = _sha(fp), fp.stat().st_size
            st, res = _call("GET", f"{b}/v1/blobs/{sha}?" + urllib.parse.urlencode({"size": size, "type": mime}), key, opener=opener)
            if st == 200:
                continue
            if st != 404:
                raise LinkError(_refused(mime, res, st))
            for wait in (1, 2, 4, 0):
                try:
                    with open(fp, "rb") as f:
                        st, res = _call("PUT", f"{b}/v1/blobs/{sha}", key, f, ctype=mime, length=size, opener=opener)
                except LinkError:
                    st, res = 0, None
                if st in (0, 503, 409) and wait:
                    time.sleep(wait)
                    continue
                break
            if st == 0:
                raise LinkError("The upload stopped before it finished (connection lost). No link was made; try Share again.")
            if st not in (200, 201):
                raise LinkError(_refused(mime, res, st))
        st, res = _call("POST", f"{b}/v1/cards", key, {"idem": prep["idem"], "payload": prep["payload"]}, opener=opener)
    if st == 409 and isinstance(res, dict) and "not uploaded" in str(res.get("error")):
        raise _Retry()
    if st not in (200, 201) or not isinstance(res, dict) or not re.fullmatch(re.escape(b) + r"/c/[a-z2-7]{26}", res.get("url") or ""):
        raise LinkError(((res or {}).get("error") if isinstance(res, dict) else None) or f"The sharing service refused the card ({st}). No link was made.")
    return res, prep


def delete_link(app_dir: Path, link_id: str, opener=None) -> dict:
    if not re.fullmatch(r"[a-z2-7]{26}", link_id or ""):
        raise LinkError("Unknown link.")
    c = ensure_owner(app_dir, opener)
    st, res = _call("DELETE", f"{c['service']}/v1/cards/{link_id}", c["owner_key"], opener=opener)
    if st not in (200, 404):
        raise LinkError((res or {}).get("error", f"The sharing service didn't delete it ({st})."))
    with _lock:
        log = _log(app_dir)
        log["links"] = [x for x in log["links"] if x["id"] != link_id]
        _write_log(app_dir, log)
    return {"deleted": True, "was_there": st == 200}


def links_for(app_dir: Path, card_id: str, sel: str | None = None) -> list[dict]:
    out = [{**{k: x.get(k) for k in ("id", "url", "title", "created")}, "current": bool(sel and x.get("sel") == sel)}
           for x in _log(app_dir)["links"] if x.get("card_id") == card_id and re.fullmatch(r"[a-z2-7]{26}", str(x.get("id")))]
    return sorted(out, key=lambda x: x.get("created") or "", reverse=True)
