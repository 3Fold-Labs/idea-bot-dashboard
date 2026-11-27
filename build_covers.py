#!/usr/bin/env python3
"""Pick a cover image for each current card: saved media, the source's preview image, or a generated image in covers/generated/."""
from __future__ import annotations
import argparse, hashlib, json, os, subprocess, sys, tempfile
from datetime import datetime
from pathlib import Path
import owner as ow

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import server

try:
    from PIL import Image, ImageStat
except ImportError:
    raise ImportError("Pillow is required for covers (python3 -m pip install pillow)")

MAX_W = 1600
GEN_EXTS = (".jpg", ".jpeg", ".png", ".webp")


def generated_for(covers: Path, rel: str) -> Path | None:
    """The cover image generated from this card's content, if one was saved (covers/generated/<card file stem>.<ext>)."""
    stem = Path(rel).stem
    for ext in GEN_EXTS:
        f = covers / "generated" / f"{stem}{ext}"
        if f.is_file():
            return f
    return None


def sha256(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def card_key(rel: str) -> str:
    return hashlib.sha1(("cover:" + rel).encode()).hexdigest()[:16]


def save_jpeg(im: Image.Image, dst: Path) -> tuple[int, int]:
    im = im.convert("RGB")
    if im.width > MAX_W:
        im = im.resize((MAX_W, round(im.height * MAX_W / im.width)), Image.LANCZOS)
    tmp = dst.with_suffix(".tmp.jpg")
    im.save(tmp, "JPEG", quality=86, optimize=True, progressive=True)
    os.replace(tmp, dst)
    return im.width, im.height


def brightness(im: Image.Image) -> float:
    return ImageStat.Stat(im.convert("L").resize((64, 64))).mean[0]


def video_frame(video: Path) -> Image.Image | None:
    try:
        dur = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(video)],
                                   capture_output=True, text=True, timeout=30).stdout.strip() or 0)
    except (ValueError, subprocess.SubprocessError, FileNotFoundError):
        dur = 0
    best = None
    with tempfile.TemporaryDirectory() as t:
        for frac in (0.25, 0.4, 0.1, 0.6):
            out = Path(t) / f"f{frac}.png"
            ts = max(0.0, dur * frac) if dur else 1.0
            r = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{ts:.2f}", "-i", str(video), "-vf", "thumbnail=60",
                                "-frames:v", "1", "-y", str(out)], capture_output=True, timeout=120)
            if r.returncode or not out.exists():
                continue
            im = Image.open(out); im.load()
            b = brightness(im)
            if best is None or abs(b - 120) < abs(best[0] - 120):
                best = (b, im.copy())
            if 60 <= b <= 200:
                break
    return best[1] if best else None


def frame_at(video: Path, ts: float, crop=None) -> Image.Image | None:
    with tempfile.TemporaryDirectory() as t:
        out = Path(t) / "f.png"
        r = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{ts:.3f}", "-i", str(video), "-frames:v", "1", "-y", str(out)],
                           capture_output=True, timeout=120)
        if r.returncode or not out.exists():
            return None
        im = Image.open(out); im.load()
    if crop:
        l, tp, rt, b = (int(v) for v in crop)
        if not (0 <= l < rt <= im.width and 0 <= tp < b <= im.height):
            raise ValueError("override crop is outside the frame")
        im = im.crop((l, tp, rt, b))
    return im


def load_overrides(covers: Path) -> dict:
    try:
        d = json.loads((covers / "overrides.json").read_text("utf-8"))
        return d.get("overrides", {}) if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _stat_sig(path: str) -> str:
    st = os.stat(path)
    return f"{path}|{st.st_size}|{st.st_mtime_ns}"


def load_manifest(covers: Path) -> dict:
    try:
        return json.loads((covers / "manifest.json").read_text("utf-8"))
    except (OSError, ValueError):
        return {}


def update(idx: dict, covers: Path, force: bool = False) -> dict:
    files = covers / "files"
    files.mkdir(parents=True, exist_ok=True)
    fetched = (json.loads((covers / "source" / "fetched.json").read_text("utf-8")).get("fetched", {})
               if (covers / "source" / "fetched.json").exists() else {})
    plan = (json.loads((covers / "source_media_plan.json").read_text("utf-8")) if (covers / "source_media_plan.json").exists() else {})
    unavailable = {u["card"]: u["reason"] for u in plan.get("unavailable", [])}
    overrides = load_overrides(covers)
    old = load_manifest(covers)
    old_covers, old_missing = old.get("covers", {}), old.get("missing", {})
    manifest, missing, problems, built, kept = dict(old_covers), {}, [], [], 0
    for c in idx["cards"]:
        if c["scope"] != "current":
            continue
        rel, key = c["rel"], card_key(c["rel"])
        dst = files / f"{key}.jpg"
        own = [x for x in c["assets"] if not x.get("linked")]
        imgs = [x for x in own if x["kind"] == "image"]
        vids = [x for x in own if x["kind"] == "video"]
        try:
            want, ov = None, overrides.get(rel)
            gen = generated_for(covers, rel)
            if ov and ov.get("generated"):
                if gen is None:
                    problems.append(f"{rel}: override asks for the generated cover but covers/generated has none; using the automatic cover")
                else:
                    want = ("generated", str(gen), _stat_sig(str(gen)))
                ov = None
            elif ov and ov.get("image"):
                im_ = next((x for x in imgs if Path(x["abs"]).name == ov.get("image")), None)
                if im_ is None:
                    problems.append(f"{rel}: override image {ov.get('image')!r} is not saved with this card; using the automatic cover")
                else:
                    want = ("saved-image", im_["abs"], _stat_sig(im_["abs"]) + "|override")
                ov = None
            elif ov:
                v = next((x for x in vids if Path(x["abs"]).name == ov.get("video")), None)
                if v is None:
                    problems.append(f"{rel}: override video {ov.get('video')!r} is not saved with this card; using the automatic cover")
                    ov = None
                else:
                    ts, crop = float(ov.get("time", 1.0)), ov.get("crop")
                    want = ("video-frame", v["abs"], _stat_sig(v["abs"]) + f"|override|t={ts:.3f}|crop={crop}")
            if want is None and imgs:
                def score(x):
                    try:
                        with Image.open(x["abs"]) as im:
                            w, h = im.size
                        return (True, w / h >= 1.2, w * h)
                    except Exception:
                        return (False, False, 0)
                src = max(imgs, key=score)
                if score(src)[0]:
                    want = ("saved-image", src["abs"], _stat_sig(src["abs"]))
            if want is None and vids:
                want = ("video-frame", vids[0]["abs"], _stat_sig(vids[0]["abs"]))
            hit = None
            if want is None:
                hit = next((v for k, v in fetched.items() if c["id"].startswith(k)), None)
                f = covers / "source" / hit["file"] if hit else None
                if f and f.is_file():
                    want = ("source-media", str(f), "src|" + hit["sha256"])
            if want is None and gen is not None:
                want = ("generated", str(gen), _stat_sig(str(gen)))
            if want is None:
                manifest.pop(key, None)
                reason = next((v for k, v in unavailable.items() if c["id"].startswith(k)), None)
                missing[key] = {"card_rel": rel, "reason": reason or (old_missing.get(key) or {}).get("reason")
                                or ("conversation idea, no source link" if not c["source_urls"] else "no image saved with the card or found at the source"),
                                "generate_to": f"generated/{Path(rel).stem}.jpg"}
                continue
            kind, spath, sig = want
            prev = old_covers.get(key)
            if (not force and prev and prev.get("kind") == kind and prev.get("sig") == sig and prev.get("card_rel") == rel
                    and (covers / prev.get("file", "")).is_file()):
                kept += 1
                continue
            if kind == "saved-image":
                with Image.open(spath) as im:
                    w, h = save_jpeg(im, dst)
                entry = {"kind": kind, "illustrative": False, "source_path": spath, "source_sha256": sha256(Path(spath)),
                         "caption": "Cover: image saved with this card"}
            elif kind == "video-frame" and ov:
                im = frame_at(Path(spath), ts, crop)
                if im is None:
                    raise RuntimeError("no frame could be read at the override time")
                w, h = save_jpeg(im, dst)
                entry = {"kind": kind, "illustrative": False, "source_path": spath, "source_sha256": sha256(Path(spath)),
                         "caption": f"Cover: frame at {ts:.1f} s from the video saved with this card", "override": {"time": ts, "crop": crop}}
            elif kind == "video-frame":
                im = video_frame(Path(spath))
                if im is None:
                    raise RuntimeError("no frame could be read from the saved video")
                w, h = save_jpeg(im, dst)
                entry = {"kind": kind, "illustrative": False, "source_path": spath, "source_sha256": sha256(Path(spath)),
                         "caption": "Cover: frame from the video saved with this card"}
            elif kind == "generated":
                with Image.open(spath) as im:
                    w, h = save_jpeg(im, dst)
                entry = {"kind": kind, "illustrative": False, "source_path": spath, "source_sha256": sha256(Path(spath)),
                         "caption": "Cover: image made from this card's content"}
            else:
                if sha256(Path(spath)) != hit["sha256"]:
                    raise RuntimeError("downloaded source file does not match its recorded sha256")
                with Image.open(spath) as im:
                    w, h = save_jpeg(im, dst)
                entry = {"kind": kind, "illustrative": False, "source_url": hit["source_url"], "media_url": hit["media_url"],
                         "method": hit["method"], "fetched_at": hit["fetched_at"], "source_sha256": hit["sha256"],
                         "caption": f"Cover: {hit['what']} from the original source"}
            with Image.open(dst) as chk:
                chk.verify()
            src_id = entry.get("source_path") or entry.get("source_url")
            entry.update({"card_rel": rel, "file": f"files/{key}.jpg", "width": w, "height": h, "sha256": sha256(dst), "sig": sig,
                          "fingerprint": hashlib.sha256(f"{rel}|{kind}|{src_id}|{entry['source_sha256']}".encode()).hexdigest(),
                          "built_at": datetime.now().astimezone().isoformat(timespec="seconds")})
            manifest[key] = entry
            built.append(rel)
        except Exception as ex:
            problems.append(f"{rel}: {type(ex).__name__}: {ex}"[:200])
            if key not in manifest:
                missing[key] = {"card_rel": rel, "reason": "cover not built yet (media unreadable)"}
    manifest = {k: e for k, e in manifest.items() if e.get("kind") in ("saved-image", "video-frame", "source-media", "generated") and not e.get("illustrative")}
    changed = built or manifest != old_covers or missing != old_missing
    if changed:
        out = {"schema": "ideas-dashboard.covers.v1", "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"), "covers": manifest, "missing": missing}
        tmp = covers / f"manifest.json.tmp{os.getpid()}"
        tmp.write_text(json.dumps(out, indent=1, ensure_ascii=False), "utf-8")
        os.replace(tmp, covers / "manifest.json")
    kinds = {}
    for e in manifest.values():
        kinds[e["kind"]] = kinds.get(e["kind"], 0) + 1
    return {"built": len(built), "kept": kept, "manifest_written": bool(changed), "covers": len(manifest), "by_kind": kinds,
            "no_cover": len(missing), "problems": problems}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=None)
    ap.add_argument("--covers", default=str(HERE / "covers"))
    ap.add_argument("--force", action="store_true", help="rebuild every cover even if its source is unchanged")
    ap.add_argument("--current-dirname", default=None,
                    help="subfolder of the ideas store that holds current cards (default: owner.json, else current)")
    a = ap.parse_args(argv)
    covers = Path(a.covers)
    own = ow.load_owner(HERE)
    root = Path(a.root) if a.root else ow.resolve_ideas_root(HERE, own)
    current_dirname = a.current_dirname if a.current_dirname is not None else own.get("current_dirname")
    idx = server.Index(root, covers, current_dirname=current_dirname,
                       legacy_dirnames=own.get("legacy_dirnames") or []).build()
    res = update(idx, covers, force=a.force)
    print(json.dumps(res, indent=1))
    return 0 if not res["problems"] else 1


if __name__ == "__main__":
    sys.exit(main())
