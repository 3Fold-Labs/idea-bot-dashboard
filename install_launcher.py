#!/usr/bin/env python3
"""Install a desktop launcher for the dashboard."""
from __future__ import annotations

import argparse
import os
import shutil
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ICON = next((p for p in (HERE / "static" / "icons" / n for n in ("app-icon.png", "ideas-bot-icon.png")) if p.is_file()),
            HERE / "static" / "icons" / "app-icon.png")
MARK = "# ideas-dashboard desktop shortcut"
DESKTOP_MARK = "X-IdeasDashboard=1"
LAUNCHER_SH = HERE / "start.sh"
LAUNCHER_BAT = HERE / "Ideas Dashboard.bat"


def sh_quote(s: str) -> str:
    return "'" + s.replace("'", "'\"'\"'") + "'"


def win_quote(s: str) -> str:
    return '"' + s.replace('"', '""') + '"'


def chmod_exec(path: Path) -> None:
    if not path.is_file():
        return
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


APP_NAME = "Ideas Dashboard.app"
APP_BUNDLE = HERE / APP_NAME
APP_EXEC = "IdeasDashboard"
APP_ID = "com.threefoldlabs.ideas-dashboard-launcher"

INFO_PLIST = """<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
\t<key>CFBundleDevelopmentRegion</key>
\t<string>en</string>
\t<key>CFBundleDisplayName</key>
\t<string>Ideas Dashboard</string>
\t<key>CFBundleExecutable</key>
\t<string>IdeasDashboard</string>
\t<key>CFBundleIconFile</key>
\t<string>AppIcon</string>
\t<key>CFBundleIdentifier</key>
\t<string>com.threefoldlabs.ideas-dashboard-launcher</string>
\t<key>CFBundleInfoDictionaryVersion</key>
\t<string>6.0</string>
\t<key>CFBundleName</key>
\t<string>Ideas Dashboard</string>
\t<key>CFBundlePackageType</key>
\t<string>APPL</string>
\t<key>CFBundleShortVersionString</key>
\t<string>1.0.0</string>
\t<key>CFBundleVersion</key>
\t<string>1</string>
\t<key>LSMinimumSystemVersion</key>
\t<string>11.0</string>
\t<key>LSUIElement</key>
\t<true/>
\t<key>NSHighResolutionCapable</key>
\t<true/>
</dict>
</plist>
"""

APP_SCRIPT = """#!/bin/zsh
# Ideas Dashboard launcher. Starts the local dashboard if needed and shows its tab in Chrome.
set -eu

# This file is <dashboard folder>/Ideas Dashboard.app/Contents/MacOS/IdeasDashboard.
DIR=${0:A:h:h:h:h}
cd "$DIR" || exit 1

mkdir -p "$DIR/logs"
exec >>"$DIR/logs/launcher.log" 2>&1

LOGIN_PATH="$(/bin/zsh -lc 'printf %s "$PATH"' 2>/dev/null)" || true
if [[ -n "${LOGIN_PATH:-}" ]]; then
  PATH="$LOGIN_PATH"
  export PATH
fi

if command -v python3 >/dev/null 2>&1; then
  PY=python3
elif command -v python >/dev/null 2>&1; then
  PY=python
else
  echo "Python 3.10 or later is required. Install it and try again."
  exit 1
fi

exec "$PY" "$DIR/launch.py" start --fixed-port --show-tab "$@"
"""


def make_icns(png: Path, dest: Path) -> bool:
    """Build an .icns from a PNG with the built-in sips and iconutil tools."""
    if not png.is_file() or not shutil.which("sips") or not shutil.which("iconutil"):
        return False
    with tempfile.TemporaryDirectory() as tmp:
        iconset = Path(tmp) / "AppIcon.iconset"
        iconset.mkdir()
        for size in (16, 32, 128, 256, 512):
            for scale in (1, 2):
                px = size * scale
                name = f"icon_{size}x{size}{'@2x' if scale == 2 else ''}.png"
                r = subprocess.run(["sips", "-z", str(px), str(px), str(png), "--out", str(iconset / name)],
                                   capture_output=True, text=True)
                if r.returncode:
                    return False
        r = subprocess.run(["iconutil", "-c", "icns", str(iconset), "-o", str(dest)], capture_output=True, text=True)
        return r.returncode == 0 and dest.is_file()


def build_app(bundle: Path = APP_BUNDLE) -> dict:
    """Create the windowless launcher app inside this folder. Rebuilt on every run."""
    out: dict = {}
    if bundle.exists() and not (bundle / "Contents" / "Info.plist").is_file():
        out["app"] = f"skipped: {bundle} exists and is not a launcher app"
        return out
    if bundle.exists():
        shutil.rmtree(bundle)
    macos = bundle / "Contents" / "MacOS"
    res = bundle / "Contents" / "Resources"
    macos.mkdir(parents=True)
    res.mkdir(parents=True)
    (bundle / "Contents" / "Info.plist").write_text(INFO_PLIST, "utf-8")
    (bundle / "Contents" / "PkgInfo").write_text("APPL????", "utf-8")
    exe = macos / APP_EXEC
    exe.write_text(APP_SCRIPT, "utf-8")
    exe.chmod(0o755)
    out["app"] = str(bundle)
    out["app_icon"] = make_icns(ICON, res / "AppIcon.icns")
    if shutil.which("codesign"):
        r = subprocess.run(["codesign", "--force", "--sign", "-", str(bundle)], capture_output=True, text=True)
        out["codesign"] = "ad hoc" if r.returncode == 0 else "failed: " + (r.stderr or r.stdout).strip()[:200]
    return out


def install_macos(desktop: bool) -> dict:
    out = {"platform": "macos"}
    chmod_exec(HERE / "start.sh")
    chmod_exec(HERE / "stop.sh")
    chmod_exec(HERE / "launch.py")
    out.update(build_app())
    out["launcher"] = str(APP_BUNDLE)
    if desktop:
        ddir = Path.home() / "Desktop"
        ddir.mkdir(parents=True, exist_ok=True)
        old = ddir / "Ideas Dashboard.command"
        if old.is_file() and MARK in old.read_text("utf-8", "replace"):
            old.unlink()
            out["removed_old_shortcut"] = str(old)
        d = ddir / APP_NAME
        if d.is_symlink() or not d.exists():
            if d.is_symlink():
                d.unlink()
            d.symlink_to(APP_BUNDLE)
            out["desktop"] = str(d)
        else:
            out["desktop"] = f"skipped: {d} exists and was not created by this installer"
    return out


def install_windows(desktop: bool) -> dict:
    out = {"platform": "windows", "launcher": str(LAUNCHER_BAT)}
    if desktop:
        desktop_dir = Path.home() / "Desktop"
        if not desktop_dir.is_dir():
            desktop_dir = Path.home() / "OneDrive" / "Desktop"
        lnk = desktop_dir / "Ideas Dashboard.lnk"
        bat = LAUNCHER_BAT
        ps = (
            "$s=(New-Object -ComObject WScript.Shell).CreateShortcut(" + win_quote(str(lnk)) + ");"
            "$s.TargetPath=" + win_quote(str(bat)) + ";"
            "$s.WorkingDirectory=" + win_quote(str(HERE)) + ";"
            "$s.WindowStyle=1;"
            + (f"$s.IconLocation={win_quote(str(ICON))};" if ICON.is_file() else "")
            + "$s.Description='Ideas Dashboard (local)';$s.Save()"
        )
        marker = desktop_dir / ".ideas-dashboard-shortcut-note.txt"
        if lnk.exists() and not (desktop_dir / ".ideas-dashboard.ok").exists():
            out["desktop"] = f"skipped: {lnk} exists and was not created by this installer"
        else:
            out["desktop_ps"] = "WScript.Shell CreateShortcut"
            out["desktop_target"] = str(lnk)
            if sys.platform == "win32":
                r = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True, timeout=20)
                if r.returncode == 0:
                    (desktop_dir / ".ideas-dashboard.ok").write_text(MARK, "utf-8")
                    out["desktop"] = str(lnk)
                else:
                    out["desktop"] = "PowerShell shortcut failed; use Ideas Dashboard.bat in this folder. " + (r.stderr or r.stdout)[:300]
            else:
                out["desktop"] = f"deferred (not Windows): would create {lnk}"
    return out


def _desktop_file_text() -> str:
    exec_line = f"{sh_quote(str(HERE / 'start.sh'))} --fixed-port"
    icon = str(ICON) if ICON.is_file() else ""
    lines = [
        "[Desktop Entry]",
        "Type=Application",
        "Name=Ideas Dashboard",
        "Comment=Browse your idea cards",
        f"Exec={sh_quote(str(HERE / 'start.sh'))} --fixed-port",
        f"Path={HERE}",
        f"Icon={icon}",
        "Terminal=false",
        "Categories=Office;Utility;",
        "StartupNotify=true",
        DESKTOP_MARK + "=true",
        "",
    ]
    return "\n".join(lines)


def install_linux(desktop: bool) -> dict:
    chmod_exec(HERE / "start.sh")
    chmod_exec(HERE / "stop.sh")
    chmod_exec(HERE / "launch.py")
    out = {"platform": "linux", "launcher": str(HERE / "start.sh")}
    apps = Path.home() / ".local" / "share" / "applications"
    apps.mkdir(parents=True, exist_ok=True)
    dest = apps / "ideas-dashboard.desktop"
    dest.write_text(_desktop_file_text(), "utf-8")
    dest.chmod(0o755)
    out["applications"] = str(dest)
    if desktop:
        ddir = Path.home() / "Desktop"
        ddir.mkdir(parents=True, exist_ok=True)
        d = ddir / "ideas-dashboard.desktop"
        if d.exists() and DESKTOP_MARK not in d.read_text("utf-8", "replace"):
            out["desktop"] = f"skipped: {d} exists and was not created by this installer"
        else:
            d.write_text(_desktop_file_text(), "utf-8")
            d.chmod(0o755)
            out["desktop"] = str(d)
    return out


def install(desktop: bool = False, app_dir: Path | None = None) -> dict:
    plat = sys.platform
    if plat == "darwin":
        out = install_macos(desktop)
    elif plat == "win32":
        out = install_windows(desktop)
    else:
        out = install_linux(desktop)
    for k, v in out.items():
        print(f"{k}: {v}")
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--desktop", action="store_true")
    a = ap.parse_args(argv)
    out = install(desktop=a.desktop)
    if sys.platform == "darwin" and str(out.get("app", "")).startswith("skipped"):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
