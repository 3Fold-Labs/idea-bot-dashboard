#!/usr/bin/env python3
"""Install a desktop launcher for the dashboard."""
from __future__ import annotations

import argparse
import os
import stat
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ICON = HERE / "static" / "icons" / "app-icon.png"
MARK = "# ideas-dashboard desktop shortcut"
DESKTOP_MARK = "X-IdeasDashboard=1"
LAUNCHER_SH = HERE / "start.sh"
LAUNCHER_BAT = HERE / "Ideas Dashboard.bat"
LAUNCHER_CMD = HERE / "Ideas Dashboard.command"


def sh_quote(s: str) -> str:
    return "'" + s.replace("'", "'\"'\"'") + "'"


def win_quote(s: str) -> str:
    return '"' + s.replace('"', '""') + '"'


def chmod_exec(path: Path) -> None:
    if not path.is_file():
        return
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def set_icon(target: Path, icon: Path) -> bool:
    if sys.platform != "darwin":
        return False
    js = ("ObjC.import('AppKit');var a=$.NSProcessInfo.processInfo.arguments;var n=a.count;"
          "var img=$.NSImage.alloc.initWithContentsOfFile(a.objectAtIndex(n-2));"
          "img.isNil()?'noimage':($.NSWorkspace.sharedWorkspace.setIconForFileOptions(img,a.objectAtIndex(n-1),0)?'ok':'fail')")
    r = subprocess.run(["osascript", "-l", "JavaScript", "-e", js, str(icon), str(target)],
                       capture_output=True, text=True, timeout=30)
    return r.stdout.strip() == "ok"


def has_custom_icon(target: Path) -> bool:
    if sys.platform != "darwin":
        return False
    r = subprocess.run(["xattr", "-px", "com.apple.FinderInfo", str(target)], capture_output=True, text=True)
    hexs = r.stdout.replace(" ", "").replace("\n", "")
    return r.returncode == 0 and len(hexs) >= 18 and bool(int(hexs[16:18], 16) & 0x04)


def install_macos(desktop: bool) -> dict:
    out = {"platform": "macos", "launcher": str(LAUNCHER_CMD)}
    chmod_exec(LAUNCHER_CMD)
    chmod_exec(HERE / "start.sh")
    chmod_exec(HERE / "stop.sh")
    chmod_exec(HERE / "launch.py")
    if ICON.is_file():
        out["launcher_icon"] = set_icon(LAUNCHER_CMD, ICON) and has_custom_icon(LAUNCHER_CMD)
    if desktop:
        d = Path.home() / "Desktop" / "Ideas Dashboard.command"
        if d.exists() and MARK not in d.read_text("utf-8", "replace"):
            out["desktop"] = f"skipped: {d} exists and was not created by this installer"
        else:
            d.write_text(f"#!/bin/zsh\n{MARK} (made by install_launcher.py; safe to delete)\nexec {sh_quote(str(LAUNCHER_CMD))}\n", "utf-8")
            d.chmod(0o755)
            out["desktop"] = str(d)
            if ICON.is_file():
                out["desktop_icon"] = set_icon(d, ICON) and has_custom_icon(d)
        try:
            subprocess.run(["open", "-R", str(LAUNCHER_CMD)], check=False, timeout=10)
        except OSError:
            pass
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
    if sys.platform == "darwin" and a.desktop and out.get("launcher_icon") is False:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
