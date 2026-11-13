"""Remove location, device and time metadata from images and videos before sharing."""
from __future__ import annotations

import os
import shutil
import struct
import subprocess
import tempfile
from pathlib import Path

SERVE_TYPES = ("image/jpeg", "image/png", "image/webp", "image/gif", "video/mp4", "video/webm")
OK_TYPES = SERVE_TYPES + ("video/quicktime",)
REFUSED = {"image/heic": "HEIC/HEIF photos aren't supported for links yet (browsers can't show them); save it as JPEG.",
           "image/avif": "AVIF images aren't supported for links yet; save it as JPEG or PNG.",
           "audio/mp4": "This is an audio file, not a video; only videos and images can be shared."}
MAX_MOOV = 16 << 20


class Refused(Exception):
    pass


def _ffmpeg() -> str | None:
    for c in (shutil.which("ffmpeg"), "/opt/homebrew/bin/ffmpeg", "/usr/local/bin/ffmpeg", "/usr/bin/ffmpeg"):
        if c and os.path.isfile(c) and os.access(c, os.X_OK):
            return c
    return None


MP4_BRANDS = {b"isom", b"iso2", b"iso3", b"iso4", b"iso5", b"iso6", b"iso7", b"iso8", b"iso9", b"mp41", b"mp42", b"avc1",
              b"M4V ", b"M4VH", b"M4VP", b"dash", b"mmp4", b"MSNV", b"XAVC", b"av01", b"f4v ", b"cmfc", b"cmf2"}
HEIF_BRANDS = {b"heic", b"heix", b"hevc", b"hevx", b"heim", b"heis", b"mif1", b"msf1", b"mif2"}
AVIF_BRANDS = {b"avif", b"avis"}
AUDIO_BRANDS = {b"M4A ", b"M4B ", b"M4P ", b"F4A ", b"F4B "}


def sniff(head: bytes) -> str | None:
    if head[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if head[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if head[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "image/webp"
    if head[:4] == b"\x1a\x45\xdf\xa3":
        return "video/webm" if b"webm" in head[:64] else None
    if head[4:8] == b"ftyp" and len(head) >= 12:
        major = head[8:12]
        n = min(struct.unpack(">I", head[:4])[0], len(head))
        compat = {head[i:i + 4] for i in range(16, n - 3, 4)}
        if major == b"qt  ":
            return "video/quicktime"
        if major in HEIF_BRANDS:
            return "image/heic"
        if major in AVIF_BRANDS:
            return "image/avif"
        if major in AUDIO_BRANDS:
            return "audio/mp4"
        if major in MP4_BRANDS or (compat & MP4_BRANDS and not compat & (HEIF_BRANDS | AVIF_BRANDS)):
            return "video/mp4"
        return None
    return None


def exif_orientation(tiff: bytes) -> int:
    try:
        if tiff[:6] == b"Exif\x00\x00":
            tiff = tiff[6:]
        e = {b"II": "<", b"MM": ">"}[tiff[:2]]
        off = struct.unpack(e + "I", tiff[4:8])[0]
        n = struct.unpack(e + "H", tiff[off:off + 2])[0]
        for i in range(n):
            tag, typ, cnt = struct.unpack(e + "HHI", tiff[off + 2 + 12 * i: off + 10 + 12 * i])
            if tag == 0x0112 and typ == 3:
                v = struct.unpack(e + "H", tiff[off + 10 + 12 * i: off + 12 + 12 * i])[0]
                return v if 1 <= v <= 8 else 1
    except Exception:
        pass
    return 1


def minimal_exif(orientation: int) -> bytes:
    ifd = struct.pack(">H", 1) + struct.pack(">HHIHH", 0x0112, 3, 1, orientation, 0) + struct.pack(">I", 0)
    return b"Exif\x00\x00" + b"MM\x00\x2a" + struct.pack(">I", 8) + ifd


JPEG_IMAGE = {0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF,
              0xC4, 0xCC, 0xDB, 0xDD, 0xDC}
JFIF_CANON = 16


def _jpeg_parse(b: bytes):
    if b[:2] != b"\xff\xd8":
        raise Refused("This JPEG is damaged, so it can't be cleaned.")
    segs, i, n = [], 2, len(b)
    bad = Refused("This JPEG is damaged, so it can't be cleaned.")
    while True:
        if i + 2 > n or b[i] != 0xFF:
            raise bad
        while i + 1 < n and b[i + 1] == 0xFF:
            i += 1
        if i + 2 > n:
            raise bad
        m = b[i + 1]
        if m == 0xD9:
            segs.append((m, i, i + 2))
            return segs, i + 2
        if 0xD0 <= m <= 0xD7 or m in (0x01, 0xD8):
            raise bad
        if i + 4 > n:
            raise bad
        ln = struct.unpack(">H", b[i + 2:i + 4])[0]
        if ln < 2 or i + 2 + ln > n:
            raise bad
        segs.append((m, i, i + 2 + ln))
        i += 2 + ln
        if m == 0xDA:
            j = i
            while True:
                j = b.find(b"\xff", j)
                if j < 0 or j + 1 >= n:
                    raise bad
                nx = b[j + 1]
                if nx == 0x00 or 0xD0 <= nx <= 0xD7 or nx == 0xFF:
                    j += 1 if nx == 0xFF else 2
                    continue
                break
            segs.append((None, i, j))
            i = j


def _jpeg_keep(b: bytes, m, s: int, e: int) -> bytes | None:
    seg = b[s:e]
    if m is None or m == 0xDA or m == 0xD9 or m in JPEG_IMAGE:
        return seg
    if m == 0xE0 and seg[4:9] == b"JFIF\x00" and len(seg) >= 2 + JFIF_CANON:
        body = seg[4:16]
        return b"\xff\xe0" + struct.pack(">H", JFIF_CANON) + body + b"\x00\x00"
    if m == 0xE2 and seg[4:16] == b"ICC_PROFILE\x00":
        return seg
    if m == 0xEE and seg[4:9] == b"Adobe" and len(seg) == 16:
        return seg
    return None


def clean_jpeg(b: bytes) -> bytes:
    segs, _end = _jpeg_parse(b)
    out, orient = [b[:2]], 1
    for m, s, e in segs:
        if m == 0xE1 and b[s + 4:s + 10] == b"Exif\x00\x00":
            orient = exif_orientation(b[s + 4:e])
        k = _jpeg_keep(b, m, s, e)
        if k is not None:
            out.append(k)
    if orient != 1:
        ex = minimal_exif(orient)
        out.insert(1, b"\xff\xe1" + struct.pack(">H", len(ex) + 2) + ex)
    return b"".join(out)


def _jpeg_findings(b: bytes) -> list[str]:
    try:
        segs, end = _jpeg_parse(b)
    except Refused as r:
        return [str(r)]
    f = []
    for m, s, e in segs:
        seg = b[s:e]
        if m == 0xE1 and seg[4:10] == b"Exif\x00\x00" and exif_orientation(seg[4:]) != 1 and seg[4:] == minimal_exif(exif_orientation(seg[4:])):
            continue
        k = _jpeg_keep(b, m, s, e)
        if k is None or k != seg:
            f.append(f"JPEG segment 0x{m:02X}")
    if end != len(b):
        f.append(f"{len(b) - end} bytes after the JPEG image (e.g. a second image)")
    return f


PNG_KEEP = {b"IHDR", b"PLTE", b"IDAT", b"IEND", b"tRNS", b"cHRM", b"gAMA", b"iCCP", b"sBIT", b"sRGB", b"bKGD", b"pHYs",
            b"hIST", b"acTL", b"fcTL", b"fdAT", b"cICP", b"mDCV", b"cLLI", b"mDCv", b"cLLi"}


def _png_chunks(b: bytes):
    if b[:8] != b"\x89PNG\r\n\x1a\n":
        raise Refused("This PNG is damaged, so it can't be cleaned.")
    out, i = [], 8
    while True:
        if i + 12 > len(b):
            raise Refused("This PNG is damaged, so it can't be cleaned.")
        n = struct.unpack(">I", b[i:i + 4])[0]
        t = b[i + 4:i + 8]
        if i + 12 + n > len(b):
            raise Refused("This PNG is damaged, so it can't be cleaned.")
        out.append((t, i, i + 12 + n))
        i += 12 + n
        if t == b"IEND":
            if not out or out[0][0] != b"IHDR":
                raise Refused("This PNG is damaged, so it can't be cleaned.")
            return out, i


def clean_png(b: bytes) -> bytes:
    chunks, _ = _png_chunks(b)
    out = [b[:8]]
    for t, s, e in chunks:
        if t == b"eXIf" and exif_orientation(b[s + 8:e - 4]) != 1:
            raise Refused("This PNG is rotated by its metadata, so it can't be cleaned without turning it; save it upright and try again.")
        if t in PNG_KEEP:
            out.append(b[s:e])
    return b"".join(out)


def _png_findings(b: bytes) -> list[str]:
    try:
        chunks, end = _png_chunks(b)
    except Refused as r:
        return [str(r)]
    f = [f"PNG chunk {t.decode('latin-1')}" for t, s, e in chunks if t not in PNG_KEEP]
    if end != len(b):
        f.append(f"{len(b) - end} bytes after the PNG image")
    return f


WEBP_KEEP = {b"VP8 ", b"VP8L", b"VP8X", b"ALPH", b"ANIM", b"ANMF", b"ICCP"}
ANMF_KEEP = {b"VP8 ", b"VP8L", b"ALPH"}


def _riff_chunks(b: bytes, start: int, end: int):
    out, i = [], start
    while i < end:
        if i + 8 > end:
            raise Refused("This WebP is damaged, so it can't be cleaned.")
        n = struct.unpack("<I", b[i + 4:i + 8])[0]
        e = i + 8 + n + (n & 1)
        if e > end + (n & 1) or i + 8 + n > end:
            raise Refused("This WebP is damaged, so it can't be cleaned.")
        out.append((b[i:i + 4], i, min(e, end)))
        i = e
    return out


def _webp_bounds(b: bytes) -> int:
    if b[:4] != b"RIFF" or b[8:12] != b"WEBP" or len(b) < 20:
        raise Refused("This WebP is damaged, so it can't be cleaned.")
    end = 8 + struct.unpack("<I", b[4:8])[0]
    if end > len(b):
        raise Refused("This WebP is damaged, so it can't be cleaned.")
    return end


def _chunk(t: bytes, data: bytes) -> bytes:
    return t + struct.pack("<I", len(data)) + data + (b"\x00" if len(data) & 1 else b"")


def clean_webp(b: bytes) -> bytes:
    end = _webp_bounds(b)
    out = []
    for t, s, e in _riff_chunks(b, 12, end):
        n = struct.unpack("<I", b[s + 4:s + 8])[0]
        data = b[s + 8:s + 8 + n]
        if t == b"EXIF" and exif_orientation(data) != 1:
            raise Refused("This WebP is rotated by its metadata, so it can't be cleaned without turning it; save it upright and try again.")
        if t not in WEBP_KEEP:
            continue
        if t == b"VP8X":
            data = bytes([data[0] & ~0x0C]) + data[1:]
        if t == b"ANMF":
            inner = _riff_chunks(data, 16, len(data))
            data = data[:16] + b"".join(_chunk(it, data[i + 8:i + 8 + struct.unpack("<I", data[i + 4:i + 8])[0]]) for it, i, j in inner if it in ANMF_KEEP)
        out.append(_chunk(t, data))
    body = b"WEBP" + b"".join(out)
    return b"RIFF" + struct.pack("<I", len(body)) + body


def _webp_findings(b: bytes) -> list[str]:
    try:
        end = _webp_bounds(b)
        f = []
        for t, s, e in _riff_chunks(b, 12, end):
            if t not in WEBP_KEEP:
                f.append(f"WebP chunk {t.decode('latin-1')}")
            elif t == b"VP8X" and b[s + 8] & 0x0C:
                f.append("WebP EXIF/XMP flag")
            elif t == b"ANMF":
                n = struct.unpack("<I", b[s + 4:s + 8])[0]
                d = b[s + 8:s + 8 + n]
                f += [f"WebP frame chunk {it.decode('latin-1')}" for it, i, j in _riff_chunks(d, 16, len(d)) if it not in ANMF_KEEP]
        if end != len(b):
            f.append(f"{len(b) - end} bytes after the WebP image")
        return f
    except Refused as r:
        return [str(r)]


def _gif_parse(b: bytes):
    bad = Refused("This GIF is damaged, so it can't be cleaned.")
    if b[:6] not in (b"GIF87a", b"GIF89a") or len(b) < 13:
        raise bad
    flags = b[10]
    i = 13 + (3 * (2 << (flags & 7)) if flags & 0x80 else 0)
    if i > len(b):
        raise bad
    blocks = [("head", b[:i])]

    def subblocks(j):
        while True:
            if j >= len(b):
                raise bad
            n = b[j]
            if n == 0:
                return j + 1
            j += 1 + n

    images = 0
    while True:
        if i >= len(b):
            raise bad
        c = b[i]
        if c == 0x3B:
            if not images:
                raise bad
            return blocks, i + 1
        if c == 0x2C:
            if i + 10 > len(b):
                raise bad
            lf = b[i + 9]
            j = i + 10 + (3 * (2 << (lf & 7)) if lf & 0x80 else 0)
            if j >= len(b):
                raise bad
            e = subblocks(j + 1)
            blocks.append(("image", b[i:e])); images += 1; i = e
        elif c == 0x21:
            if i + 2 > len(b):
                raise bad
            label = b[i + 1]
            e = subblocks(i + 2)
            raw = b[i:e]
            if label == 0xF9:
                if len(raw) != 8 or raw[2] != 4:
                    raise bad
                blocks.append(("gce", raw))
            elif label == 0xFF and raw[2] == 11 and raw[3:14] in (b"NETSCAPE2.0", b"ANIMEXTS1.0") and len(raw) >= 19 and raw[14] == 3 and raw[15] == 1:
                canon = b"\x21\xff\x0bNETSCAPE2.0\x03\x01" + raw[16:18] + b"\x00"
                blocks.append(("loop" if raw == canon else "loop-extra", canon))
            else:
                blocks.append(("drop", raw))
            i = e
        else:
            raise bad


def clean_gif(b: bytes) -> bytes:
    blocks, _ = _gif_parse(b)
    out = [x for k, x in blocks if k != "drop"]
    head = bytearray(out[0])
    if any(k in ("gce", "loop", "loop-extra") for k, _ in blocks):
        head[:6] = b"GIF89a"
    return bytes(head) + b"".join(out[1:]) + b"\x3b"


def _gif_findings(b: bytes) -> list[str]:
    try:
        blocks, end = _gif_parse(b)
    except Refused as r:
        return [str(r)]
    f = ["GIF extension block (comment / application data)" for k, _ in blocks if k == "drop"]
    f += ["GIF loop block with extra data" for k, _ in blocks if k == "loop-extra"]
    if end != len(b):
        f.append(f"{len(b) - end} bytes after the GIF image")
    return f


CONTAINERS = {b"moov", b"trak", b"mdia", b"minf", b"stbl", b"edts", b"dinf", b"mvex", b"moof", b"traf", b"mfra"}
ALLOWED = {
    None: {b"ftyp", b"moov", b"mdat", b"free", b"skip", b"wide", b"moof", b"mfra", b"sidx", b"styp"},
    b"moov": {b"mvhd", b"trak", b"mvex", b"iods"},
    b"trak": {b"tkhd", b"edts", b"mdia"},
    b"edts": {b"elst"},
    b"mdia": {b"mdhd", b"hdlr", b"minf"},
    b"minf": {b"vmhd", b"smhd", b"dinf", b"stbl"},
    b"dinf": {b"dref"},
    b"stbl": {b"stsd", b"stts", b"ctts", b"cslg", b"stsc", b"stsz", b"stz2", b"stco", b"co64", b"stss", b"stps", b"sdtp",
              b"sbgp", b"sgpd", b"subs", b"saiz", b"saio", b"padb"},
    b"mvex": {b"mehd", b"trex", b"leva"},
    b"moof": {b"mfhd", b"traf"},
    b"traf": {b"tfhd", b"tfdt", b"trun", b"sbgp", b"sgpd", b"subs", b"saiz", b"saio"},
    b"mfra": {b"tfra", b"mfro"},
}
PADDING = {b"free", b"skip", b"wide"}
VIDEO_CODECS = {b"avc1", b"avc3", b"hvc1", b"hev1", b"av01", b"vp09"}
AUDIO_CODECS = {b"mp4a", b"Opus", b"fLaC", b"ac-3", b"ec-3"}
TIMED = {b"mvhd", b"tkhd", b"mdhd"}


class _MP4:

    def __init__(self, f, size: int):
        self.f, self.size = f, size
        self.blank = []
        self.zero = []
        self.mdat = []
        self.tracks = {}
        self.ranges = []
        self.ftyp = None
        self.problems = []
        self.fragmented = False
        self._parse()

    def read(self, pos: int, n: int) -> bytes:
        self.f.seek(pos)
        b = self.f.read(n)
        if len(b) != n:
            raise Refused("This video file is damaged, so it can't be cleaned.")
        return b

    def boxes(self, start: int, end: int, buf: bytes | None = None, base: int = 0):
        pos = start
        while pos < end:
            if pos + 8 > end:
                if buf is None and all(x == 0 for x in self.read(pos, end - pos)):
                    return
                raise Refused("This video file is damaged, so it can't be cleaned.")
            h = buf[pos - base:pos - base + 16] if buf is not None else self.read(pos, min(16, end - pos))
            size, typ = struct.unpack(">I4s", h[:8])
            hdr = 8
            if size == 1:
                if len(h) < 16:
                    raise Refused("This video file is damaged, so it can't be cleaned.")
                size = struct.unpack(">Q", h[8:16])[0]; hdr = 16
            elif size == 0:
                size = end - pos
            if size < hdr or pos + size > end:
                raise Refused("This video file is damaged, so it can't be cleaned.")
            yield typ, pos, size, hdr
            pos += size

    def _parse(self):
        top = list(self.boxes(0, self.size))
        if not top or top[0][0] != b"ftyp":
            raise Refused("This video file is damaged, so it can't be cleaned.")
        self.ftyp = top[0]
        moovs = [b for b in top if b[0] == b"moov"]
        if len(moovs) != 1:
            raise Refused("This video file is damaged, so it can't be cleaned.")
        for typ, pos, size, hdr in top:
            if typ == b"mdat":
                self.mdat.append((pos + hdr, pos + size))
            elif typ in PADDING:
                self.zero.append((pos + hdr, pos + size))
            elif typ not in ALLOWED[None]:
                self.blank.append((pos, size, hdr))
        t, pos, size, hdr = moovs[0]
        if size > MAX_MOOV:
            raise Refused("This video's index is unusually large, so it can't be cleaned.")
        moov = self.read(pos, size)
        self._walk(moov, pos, pos + hdr, pos + size, b"moov", None)
        for typ, mpos, msize, mhdr in top:
            if typ == b"moof":
                self.fragmented = True
                if msize > MAX_MOOV:
                    raise Refused("This video's index is unusually large, so it can't be cleaned.")
                self._moof(self.read(mpos, msize), mpos, mhdr)
            elif typ == b"mfra":
                self._walk(self.read(mpos, msize), mpos, mpos + mhdr, mpos + msize, b"mfra", None)
        if not any(tr.get("kept") and tr["handler"] == b"vide" for tr in self.tracks.values()):
            raise Refused("No playable video track was found in this file.")

    def _walk(self, buf: bytes, base: int, start: int, end: int, parent: bytes, trak: dict | None):
        for typ, pos, size, hdr in self.boxes(start, end, buf, base):
            body = buf[pos - base + hdr:pos - base + size]
            if typ in PADDING:
                self.zero.append((pos + hdr, pos + size)); continue
            if typ not in ALLOWED.get(parent, set()):
                self.blank.append((pos, size, hdr)); continue
            if typ == b"trak":
                tr = {"box": (pos, size, hdr), "handler": None, "codec": None, "stbl": {}, "id": None}
                self._walk(buf, base, pos + hdr, pos + size, typ, tr)
                if tr["id"] is None:
                    raise Refused("This video file is damaged, so it can't be cleaned.")
                tr["kept"] = tr["handler"] in (b"vide", b"soun")
                if not tr["kept"]:
                    self.blank.append((pos, size, hdr))
                self.tracks[tr["id"]] = tr
                continue
            if typ in TIMED:
                v = body[0] if body else 0
                n = 8 if v == 1 else 4
                self.zero.append((pos + hdr + 4, pos + hdr + 4 + 2 * n))
                if typ == b"tkhd" and trak is not None:
                    trak["id"] = struct.unpack(">I", body[4 + 2 * n:8 + 2 * n])[0]
            if typ == b"hdlr" and trak is not None:
                trak["handler"] = body[8:12]
                if len(body) > 24:
                    self.zero.append((pos + hdr + 24, pos + size))
            if typ == b"dref":
                self._dref(body, pos + hdr)
            if typ == b"stsd" and trak is not None:
                self._stsd(body, trak)
            if typ == b"trex":
                tid, sdi, dur, sz, fl = struct.unpack(">IIIII", body[4:24])
                self.tracks.setdefault("trex", {})[tid] = {"size": sz}
            if parent == b"stbl" and trak is not None:
                trak["stbl"][typ] = body
            if typ in CONTAINERS:
                self._walk(buf, base, pos + hdr, pos + size, typ, trak)

    def _dref(self, body: bytes, at: int):
        n = struct.unpack(">I", body[4:8])[0]
        p = 8
        for _ in range(n):
            esize, etyp = struct.unpack(">I4s", body[p:p + 8])
            flags = int.from_bytes(body[p + 9:p + 12], "big")
            if not flags & 1:
                raise Refused("This video points to other files for its pictures, so it can't be shared on its own.")
            if esize > 12:
                self.zero.append((at + p + 12, at + p + esize))
            p += esize

    def _stsd(self, body: bytes, trak: dict):
        if len(body) < 16:
            raise Refused("This video file is damaged, so it can't be cleaned.")
        trak["codec"] = body[12:16]
        trak["audio_v"] = struct.unpack(">H", body[16 + 8:16 + 10])[0] if len(body) >= 26 else 0
        trak["stsd_has"] = body[16:]

    def _moof(self, buf: bytes, mpos: int, mhdr: int):
        prev_end, first_traf = mpos, True
        for typ, pos, size, hdr in self.boxes(mpos + mhdr, mpos + len(buf), buf, mpos):
            body = buf[pos - mpos + hdr:pos - mpos + size]
            if typ in PADDING:
                self.zero.append((pos + hdr, pos + size)); continue
            if typ not in ALLOWED[b"moof"]:
                self.blank.append((pos, size, hdr)); continue
            if typ != b"traf":
                continue
            tfhd, runs = None, []
            for t2, p2, s2, h2 in self.boxes(pos + hdr, pos + size, buf, mpos):
                b2 = buf[p2 - mpos + h2:p2 - mpos + s2]
                if t2 in PADDING:
                    self.zero.append((p2 + h2, p2 + s2)); continue
                if t2 not in ALLOWED[b"traf"]:
                    self.blank.append((p2, s2, h2)); continue
                if t2 == b"tfhd":
                    tfhd = b2
                elif t2 == b"trun":
                    runs.append(b2)
            if tfhd is None:
                raise Refused("This video file is damaged, so it can't be cleaned.")
            fl = int.from_bytes(tfhd[1:4], "big")
            tid = struct.unpack(">I", tfhd[4:8])[0]
            q = 8
            base = None
            if fl & 0x1:
                base = struct.unpack(">Q", tfhd[q:q + 8])[0]; q += 8
            if fl & 0x2:
                q += 4
            if fl & 0x8:
                q += 4
            dsize = None
            if fl & 0x10:
                dsize = struct.unpack(">I", tfhd[q:q + 4])[0]; q += 4
            if base is None:
                base = mpos if (fl & 0x20000 or first_traf) else prev_end
            first_traf = False
            if dsize is None:
                dsize = (self.tracks.get("trex", {}).get(tid) or {}).get("size", 0)
            tr = self.tracks.get(tid)
            kept = bool(tr and tr.get("kept"))
            ptr = base
            for r in runs:
                rf = int.from_bytes(r[1:4], "big")
                cnt = struct.unpack(">I", r[4:8])[0]
                q = 8
                if rf & 0x1:
                    ptr = base + struct.unpack(">i", r[q:q + 4])[0]; q += 4
                if rf & 0x4:
                    q += 4
                per = sum(4 for bit in (0x100, 0x200, 0x400, 0x800) if rf & bit)
                if q + per * cnt > len(r):
                    raise Refused("This video file is damaged, so it can't be cleaned.")
                start = ptr
                if not rf & 0x200:
                    ptr += dsize * cnt
                else:
                    for k in range(cnt):
                        o = q + per * k + (4 if rf & 0x100 else 0)
                        ptr += struct.unpack(">I", r[o:o + 4])[0]
                if kept:
                    self.ranges.append((start, ptr))
                prev_end = ptr

    def sample_ranges(self):
        out = list(self.ranges)
        for tid, tr in self.tracks.items():
            if tid == "trex" or not tr.get("kept"):
                continue
            st = tr["stbl"]
            if b"stco" in st:
                n = struct.unpack(">I", st[b"stco"][4:8])[0]
                chunks = struct.unpack(f">{n}I", st[b"stco"][8:8 + 4 * n])
            elif b"co64" in st:
                n = struct.unpack(">I", st[b"co64"][4:8])[0]
                chunks = struct.unpack(f">{n}Q", st[b"co64"][8:8 + 8 * n])
            else:
                chunks = ()
            if b"stsz" in st:
                us, n = struct.unpack(">II", st[b"stsz"][4:12])
                if n > 2_000_000:
                    raise Refused("This video's index is unusually large, so it can't be cleaned.")
                sizes = [us] * n if us else list(struct.unpack(f">{n}I", st[b"stsz"][12:12 + 4 * n]))
            elif b"stz2" in st:
                fs = st[b"stz2"][7]; n = struct.unpack(">I", st[b"stz2"][8:12])[0]; d = st[b"stz2"][12:]
                if fs == 16:
                    sizes = list(struct.unpack(f">{n}H", d[:2 * n]))
                elif fs == 8:
                    sizes = list(d[:n])
                else:
                    sizes = [(d[k // 2] >> (4 if k % 2 == 0 else 0)) & 15 for k in range(n)]
            else:
                sizes = []
            stsc = st.get(b"stsc", b"\0" * 8)
            ne = struct.unpack(">I", stsc[4:8])[0]
            ents = [struct.unpack(">III", stsc[8 + 12 * k:20 + 12 * k]) for k in range(ne)]
            if len(sizes) > 2_000_000 or len(chunks) > 2_000_000:
                raise Refused("This video's index is unusually large, so it can't be cleaned.")
            si, ei, spc = 0, 0, 0
            for ci, off in enumerate(chunks, 1):
                while ei < len(ents) and ents[ei][0] <= ci:
                    spc = ents[ei][1]; ei += 1
                start = off
                for _ in range(spc):
                    if si >= len(sizes):
                        break
                    off += sizes[si]; si += 1
                out.append((start, off))
            if chunks and si != len(sizes):
                raise Refused("This video file is damaged, so it can't be cleaned.")
        out.sort()
        merged = []
        for s, e in out:
            if merged and s <= merged[-1][1]:
                merged[-1][1] = max(merged[-1][1], e)
            else:
                merged.append([s, e])
        return merged

    def unused_media(self):
        used = self.sample_ranges()
        for s, e in used:
            if not any(ms <= s and e <= me for ms, me in self.mdat) and e > s:
                raise Refused("This video file is damaged, so it can't be cleaned.")
        gaps = []
        for ms, me in self.mdat:
            p = ms
            for s, e in used:
                if e <= p or s >= me:
                    continue
                if s > p:
                    gaps.append((p, s))
                p = max(p, e)
            if p < me:
                gaps.append((p, me))
        return gaps

    def codec_problems(self) -> list[str]:
        out = []
        for tid, tr in self.tracks.items():
            if tid == "trex" or not tr.get("kept"):
                continue
            c = tr.get("codec") or b"?"
            if tr["handler"] == b"vide" and c not in VIDEO_CODECS:
                out.append(f"video codec {c.decode('latin-1').strip()!r} that browsers can't play")
            if tr["handler"] == b"soun" and c not in AUDIO_CODECS:
                out.append(f"audio codec {c.decode('latin-1').strip()!r} that browsers can't play")
        return out


def _nonzero(f, s: int, e: int) -> bool:
    f.seek(s)
    left = e - s
    while left:
        b = f.read(min(1 << 20, left))
        if not b:
            return False
        if b.count(0) != len(b):
            return True
        left -= len(b)
    return False


def _zero(f, s: int, e: int):
    f.seek(s)
    left = e - s
    while left:
        n = min(1 << 20, left); f.write(b"\x00" * n); left -= n


def clean_mp4_inplace(path: Path):
    with open(path, "r+b") as f:
        m = _MP4(f, os.fstat(f.fileno()).st_size)
        cp = m.codec_problems()
        if cp:
            raise Refused(f"This video uses {cp[0]}; export it as an H.264 MP4 and try again.")
        gaps = m.unused_media()
        for pos, size, hdr in m.blank:
            f.seek(pos + 4); f.write(b"free")
            _zero(f, pos + hdr, pos + size)
        for s, e in m.zero + gaps:
            _zero(f, s, e)


def _mp4_findings(path: Path) -> list[str]:
    with open(path, "rb") as f:
        try:
            m = _MP4(f, os.fstat(f.fileno()).st_size)
            gaps = m.unused_media()
        except Refused as r:
            return [str(r)]
        major = m.read(m.ftyp[1] + 8, 4)
        out = [] if major in MP4_BRANDS else [f"brand {major!r} is not MP4"]
        out += m.codec_problems()
        out += [f"MP4 box {m.read(p + 4, 4).decode('latin-1')}" for p, s, h in m.blank]
        out += ["MP4 times / names / padding not blank" for s, e in m.zero if _nonzero(f, s, e)][:1]
        out += ["MP4 media bytes no track uses" for s, e in gaps if _nonzero(f, s, e)][:1]
        return out


def _mov_to_mp4(src: Path, dst: Path):
    shutil.copyfile(src, dst)
    with open(dst, "r+b") as f:
        m = _MP4(f, os.fstat(f.fileno()).st_size)
        cp = m.codec_problems()
        if cp:
            raise Refused(f"This video uses {cp[0]}; export it as an H.264 MP4 and try again.")
        simple = not m.codec_problems() and all(tid == "trex" or not tr.get("kept") or tr["handler"] != b"soun"
                                                or (tr.get("audio_v") == 0 and b"wave" not in tr.get("stsd_has", b"")) for tid, tr in m.tracks.items())
        if simple:
            t, pos, size, hdr = m.ftyp
            n = size - hdr - 8
            compat = (b"isom" + b"mp42" + b"mp41") * (n // 12 + 1)
            f.seek(pos + hdr); f.write(b"mp42" + b"\x00\x00\x00\x00" + compat[:n - n % 4] + b"\x00" * (n % 4))
            return
    ff = _ffmpeg()
    if not ff:
        raise Refused("This .mov needs converting to MP4 first, which needs ffmpeg on this computer (see INSTALL.txt); or save it as .mp4.")
    out = dst.with_suffix(".conv.mp4")
    try:
        r = subprocess.run([ff, "-nostdin", "-v", "error", "-y", "-i", str(src), "-map", "0:v:0", "-map", "0:a:0?", "-c", "copy",
                            "-map_metadata", "-1", "-map_chapters", "-1", "-fflags", "+bitexact", "-movflags", "+faststart",
                            "-f", "mp4", str(out)], capture_output=True, timeout=300)
        if r.returncode != 0 or not out.is_file():
            raise Refused("This .mov couldn't be converted to MP4 (its video or audio format can't go in an MP4); save it as .mp4.")
        os.replace(out, dst)
    except subprocess.TimeoutExpired:
        raise Refused("Converting this .mov to MP4 took too long; save it as .mp4.") from None
    finally:
        out.unlink(missing_ok=True)


EB = {"EBML": 0x1A45DFA3, "DocType": 0x4282, "Segment": 0x18538067, "Cluster": 0x1F43B675, "Tracks": 0x1654AE6B,
      "TrackEntry": 0xAE, "Info": 0x1549A966, "BlockGroup": 0xA0, "Void": 0xEC, "CRC": 0xBF}
EBML_HEAD_KEEP = {0x4286, 0x42F7, 0x42F2, 0x42F3, 0x4282, 0x4287, 0x4285}
SEG_KEEP = {0x114D9B74, 0x1549A966, 0x1654AE6B, 0x1F43B675, 0x1C53BB6B}
INFO_KEEP = {0x2AD7B1, 0x4489, 0x4D80, 0x5741}
TRACK_KEEP = {0xD7, 0x73C5, 0x83, 0xB9, 0x88, 0x55AA, 0x9C, 0x6DE7, 0x6DF8, 0x23E383, 0x23314F, 0x86, 0x63A2, 0x56AA, 0x56BB,
              0x22B59C, 0x22B59D, 0xE0, 0xE1, 0x55EE}
CLUSTER_KEEP = {0xE7, 0xA7, 0xAB, 0xA3, 0xA0}
GROUP_KEEP = {0xA1, 0x9B, 0xFB, 0x75A2, 0xFA}
WEBM_CODECS = {b"V_VP8", b"V_VP9", b"V_AV1", b"A_OPUS", b"A_VORBIS"}
SEG_LEVEL = SEG_KEEP | {0x1254C367, 0x1941A469, 0x1043A770}


def _vint(b: bytes, i: int, is_id: bool):
    if i >= len(b):
        raise Refused("This WebM video is damaged, so it can't be cleaned.")
    first = b[i]
    n = 1
    while n <= 8 and not first & (0x80 >> (n - 1)):
        n += 1
    if n > (4 if is_id else 8) or i + n > len(b):
        raise Refused("This WebM video is damaged, so it can't be cleaned.")
    v = int.from_bytes(b[i:i + n], "big")
    if is_id:
        return v, n, False
    v &= (1 << (7 * n)) - 1
    return v, n, v == (1 << (7 * n)) - 1


class _WebM:
    def __init__(self, f, size: int):
        self.f, self.size = f, size
        self.voids = []
        self.zero = []
        self.tracks = {}
        self.dead = set()
        self.problems = []
        self._parse()

    def head(self, pos: int) -> tuple:
        self.f.seek(pos)
        b = self.f.read(12)
        eid, n1, _ = _vint(b, 0, True)
        size, n2, unknown = _vint(b, n1, False)
        return eid, n1 + n2, size, unknown

    def _parse(self):
        eid, h, size, unk = self.head(0)
        if eid != EB["EBML"] or unk:
            raise Refused("This WebM video is damaged, so it can't be cleaned.")
        self.f.seek(h); hb = self.f.read(size)
        doctype = None
        for cid, cp, ch, cs in self.children(hb, 0, len(hb), h):
            if cid == EB["DocType"]:
                doctype = hb[cp - h + ch:cp - h + ch + cs]
            elif cid not in EBML_HEAD_KEEP:
                self.void(cp, ch, cs)
        if doctype != b"webm":
            raise Refused("Only WebM videos can be shared (this is another Matroska file); save it as .mp4 or .webm.")
        pos = h + size
        eid, sh, ssize, sunk = self.head(pos)
        if eid != EB["Segment"]:
            raise Refused("This WebM video is damaged, so it can't be cleaned.")
        end = self.size if sunk else pos + sh + ssize
        if end > self.size:
            raise Refused("This WebM video is damaged, so it can't be cleaned.")
        self.end = end
        p = pos + sh
        clusters = []
        while p < end:
            cid, ch, cs, cunk = self.head(p)
            if cunk and cid != EB["Cluster"]:
                raise Refused("This WebM video is damaged, so it can't be cleaned.")
            if cunk:
                cs = self._cluster_len(p + ch, end)
            if p + ch + cs > end:
                raise Refused("This WebM video is damaged, so it can't be cleaned.")
            if cid == EB["Void"]:
                self.zero.append((p + ch, p + ch + cs))
            elif cid == EB["CRC"]:
                self.void(p, ch, cs)
            elif cid not in SEG_KEEP:
                self.void(p, ch, cs)
            elif cid in (EB["Info"], EB["Tracks"]):
                if cs > MAX_MOOV:
                    raise Refused("This WebM video is damaged, so it can't be cleaned.")
                self.f.seek(p + ch); body = self.f.read(cs)
                (self._info if cid == EB["Info"] else self._tracks)(body, p + ch)
            elif cid == EB["Cluster"]:
                clusters.append((p + ch, p + ch + cs))
            p += ch + cs
        if end < self.size:
            self.trailing = (end, self.size)
        else:
            self.trailing = None
        for t, tr in self.tracks.items():
            if tr.get("type") not in (1, 2):
                self.dead.add(t)
            elif tr.get("codec") not in WEBM_CODECS:
                self.problems.append(f"{'video' if tr.get('type') == 1 else 'audio'} codec {tr.get('codec', b'?').decode('latin-1')} that browsers can't play")
        if not any(tr.get("type") == 1 for t, tr in self.tracks.items() if t not in self.dead):
            raise Refused("No playable video track was found in this file.")
        for s, e in clusters:
            self._cluster(s, e)

    def children(self, buf: bytes, start: int, end: int, base: int):
        i = start
        while i < end:
            eid, n1, _ = _vint(buf, i, True)
            size, n2, unk = _vint(buf, i + n1, False)
            if unk or i + n1 + n2 + size > end:
                raise Refused("This WebM video is damaged, so it can't be cleaned.")
            yield eid, base + i, n1 + n2, size
            i += n1 + n2 + size

    def void(self, pos: int, h: int, size: int):
        self.voids.append((pos, h, size))

    def _info(self, body: bytes, base: int):
        for cid, cp, ch, cs in self.children(body, 0, len(body), base):
            if cid == EB["Void"]:
                self.zero.append((cp + ch, cp + ch + cs))
            elif cid not in INFO_KEEP:
                self.void(cp, ch, cs)

    def _tracks(self, body: bytes, base: int):
        for cid, cp, ch, cs in self.children(body, 0, len(body), base):
            if cid == EB["Void"]:
                self.zero.append((cp + ch, cp + ch + cs)); continue
            if cid != EB["TrackEntry"]:
                self.void(cp, ch, cs); continue
            tr, b0 = {}, cp - base + ch
            for tid, tp, th, ts in self.children(body, b0, b0 + cs, base):
                v = body[tp - base + th:tp - base + th + ts]
                if tid == 0xD7:
                    tr["num"] = int.from_bytes(v, "big")
                elif tid == 0x83:
                    tr["type"] = int.from_bytes(v, "big")
                elif tid == 0x86:
                    tr["codec"] = v.rstrip(b"\x00")
                if tid == EB["Void"]:
                    self.zero.append((tp + th, tp + th + ts))
                elif tid not in TRACK_KEEP:
                    self.void(tp, th, ts)
            if "num" not in tr:
                raise Refused("This WebM video is damaged, so it can't be cleaned.")
            self.tracks[tr["num"]] = tr
            if tr.get("type") not in (1, 2):
                self.void(cp, ch, cs)

    def _cluster_len(self, start: int, end: int) -> int:
        p = start
        while p < end:
            cid, ch, cs, unk = self.head(p)
            if cid in SEG_LEVEL or cid == EB["EBML"]:
                break
            if unk:
                raise Refused("This WebM video is damaged, so it can't be cleaned.")
            p += ch + cs
        return p - start

    def _block_track(self, pos: int) -> int:
        self.f.seek(pos); b = self.f.read(8)
        v, n, _ = _vint(b, 0, False)
        return v

    def _cluster(self, start: int, end: int):
        p = start
        while p < end:
            cid, ch, cs, unk = self.head(p)
            if unk or p + ch + cs > end:
                raise Refused("This WebM video is damaged, so it can't be cleaned.")
            if cid == EB["Void"]:
                self.zero.append((p + ch, p + ch + cs))
            elif cid not in CLUSTER_KEEP:
                self.void(p, ch, cs)
            elif cid == 0xA3 and self._block_track(p + ch) in self.dead:
                self.void(p, ch, cs)
            elif cid == EB["BlockGroup"]:
                q, dead = p + ch, False
                while q < p + ch + cs:
                    gid, gh, gs, gu = self.head(q)
                    if gu or q + gh + gs > p + ch + cs:
                        raise Refused("This WebM video is damaged, so it can't be cleaned.")
                    if gid == 0xA1 and self._block_track(q + gh) in self.dead:
                        dead = True
                    if gid == EB["Void"]:
                        self.zero.append((q + gh, q + gh + gs))
                    elif gid not in GROUP_KEEP:
                        self.void(q, gh, gs)
                    q += gh + gs
                if dead:
                    self.void(p, ch, cs)
            p += ch + cs


def _void_bytes(h: int, size: int) -> bytes:
    k = min(h - 1, 8)
    size += h - 1 - k
    if k < 1 or size >= (1 << (7 * k)) - 1:
        raise Refused("This WebM video is damaged, so it can't be cleaned.")
    return b"\xec" + ((1 << (7 * k)) | size).to_bytes(k, "big")


def clean_webm_inplace(path: Path):
    with open(path, "r+b") as f:
        w = _WebM(f, os.fstat(f.fileno()).st_size)
        if w.problems:
            raise Refused(f"This video uses {w.problems[0]}; save it as an H.264 MP4 and try again.")
        for pos, h, size in w.voids:
            vb = _void_bytes(h, size)
            f.seek(pos); f.write(vb); _zero(f, pos + len(vb), pos + h + size)
        for s, e in w.zero:
            _zero(f, s, e)
        if w.trailing:
            f.truncate(w.trailing[0])


def _webm_findings(path: Path) -> list[str]:
    with open(path, "rb") as f:
        try:
            w = _WebM(f, os.fstat(f.fileno()).st_size)
        except Refused as r:
            return [str(r)]
        out = list(w.problems)
        out += ["WebM element 0x%X" % _vint(_read_at(f, pos, 4), 0, True)[0] for pos, h, s in w.voids]
        out += ["WebM padding not blank" for s, e in w.zero if _nonzero(f, s, e)][:1]
        if w.trailing:
            out.append("bytes after the WebM video")
        return out


def _read_at(f, pos: int, n: int) -> bytes:
    f.seek(pos)
    return f.read(n)


def check_type(mime: str, served: bool = True):
    if mime in REFUSED:
        raise Refused(REFUSED[mime])
    if mime not in (SERVE_TYPES if served else OK_TYPES):
        raise Refused("Only JPEG, PNG, WebP and GIF images and MP4, MOV and WebM videos can be shared.")


def output_type(mime: str) -> str:
    return "video/mp4" if mime == "video/quicktime" else mime


_BROKEN = (struct.error, IndexError, ValueError, OverflowError, KeyError, UnicodeDecodeError)


def _damaged(mime: str) -> Refused:
    return Refused(("This video" if mime.startswith("video/") else "This image") + " file is damaged, so it can't be cleaned.")


def cleaned_copy(src: Path, mime: str, tmpdir: Path | None = None) -> Path:
    check_type(mime, served=False)
    with open(src, "rb") as f:
        head = f.read(64)
    if sniff(head) != mime:
        raise Refused("This file's contents don't match its type.")
    fd, tmp = tempfile.mkstemp(dir=tmpdir, suffix=".clean")
    os.close(fd)
    tmp = Path(tmp)
    try:
        if mime == "video/quicktime":
            _mov_to_mp4(Path(src), tmp)
            clean_mp4_inplace(tmp)
        elif mime == "video/mp4":
            shutil.copyfile(src, tmp)
            clean_mp4_inplace(tmp)
        elif mime == "video/webm":
            shutil.copyfile(src, tmp)
            clean_webm_inplace(tmp)
        else:
            b = Path(src).read_bytes()
            tmp.write_bytes({"image/jpeg": clean_jpeg, "image/png": clean_png, "image/webp": clean_webp, "image/gif": clean_gif}[mime](b))
        out = output_type(mime)
        with open(tmp, "rb") as f:
            if sniff(f.read(64)) != out:
                raise Refused("Couldn't turn this file into a plain shareable one.")
        left = findings(tmp, out)
        if left:
            raise Refused("Couldn't remove this file's metadata (" + left[0] + ").")
        return tmp
    except _BROKEN:
        tmp.unlink(missing_ok=True)
        raise _damaged(mime) from None
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def findings(path: Path, mime: str) -> list[str]:
    check_type(mime)
    try:
        return _findings(Path(path), mime)
    except _BROKEN:
        return [str(_damaged(mime))]


def _findings(path: Path, mime: str) -> list[str]:
    if mime == "video/mp4":
        return _mp4_findings(Path(path))
    if mime == "video/webm":
        return _webm_findings(Path(path))
    b = Path(path).read_bytes()
    return {"image/jpeg": _jpeg_findings, "image/png": _png_findings, "image/webp": _webp_findings, "image/gif": _gif_findings}[mime](b)
