#!/usr/bin/env python3
"""Set up, start, stop and check the Ideas Dashboard."""
from __future__ import annotations

import argparse
import glob
import http.client
import json
import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime
from urllib.parse import urlparse
from pathlib import Path

import owner as ow

APP_DIR = Path(__file__).resolve().parent
SERVER = APP_DIR / "server.py"
STATE_FILE = APP_DIR / "server-state.json"
UI_STATE = APP_DIR / "ui-state.json"
LOG_DIR = APP_DIR / "logs"
LOG_FILE = LOG_DIR / "server.log"
LAUNCH_LOG = LOG_DIR / "launch.log"
PORT_RANGE = range(8765, 8800)
DEFAULT_FIXED_PORT = 8769
MIN_PY = (3, 10)


def python_executable() -> str:
    exe = sys.executable
    if exe and Path(exe).exists():
        return exe
    for name in (("py", "-3") if os.name == "nt" else (), "python3", "python"):
        if isinstance(name, tuple):
            found = shutil.which(name[0])
            if found:
                return found
        else:
            found = shutil.which(name)
            if found:
                return found
    return sys.executable or "python3"


def server_python() -> str:
    """Interpreter for the server: this one if it has Pillow (covers need it), else the first Python 3.10+ on PATH (or in a
    common install folder) that does, else this one. Stops a launcher whose PATH puts a bare Python first from silently disabling covers."""
    here = python_executable()
    if _has_module("PIL"):
        return here
    seen = {str(Path(here).resolve())}
    cands = [Path(d) / n for d in os.environ.get("PATH", "").split(os.pathsep) if d for n in ("python3", "python")]
    home = Path.home()
    for pat in (".local/share/mise/installs/python/*/bin/python3", ".pyenv/versions/*/bin/python3", ".asdf/installs/python/*/bin/python3"):
        cands += sorted(home.glob(pat), reverse=True)
    for pat in ("/Library/Frameworks/Python.framework/Versions/3.*/bin/python3", "/opt/homebrew/bin/python3.*", "/usr/local/bin/python3.*"):
        cands += sorted((Path(x) for x in glob.glob(pat) if not x.endswith("-config")), reverse=True)
    for f in cands:
        try:
            if not f.is_file() or str(f.resolve()) in seen:
                continue
            seen.add(str(f.resolve()))
            r = subprocess.run([str(f), "-c", "import sys, PIL; sys.exit(0 if sys.version_info >= (3, 10) else 1)"],
                               capture_output=True, timeout=15)
        except (OSError, subprocess.SubprocessError):
            continue
        if r.returncode == 0:
            return str(f)
    return here


def python_ok() -> tuple[bool, str]:
    v = sys.version_info
    ok = (v.major, v.minor) >= MIN_PY
    return ok, f"Python {v.major}.{v.minor}.{v.micro} ({python_executable()})"


def pid_is_running(pid: int, platform: str | None = None) -> bool:
    if not pid or pid <= 0:
        return False
    plat = platform or sys.platform
    if plat == "win32":
        try:
            import ctypes
            SYNCHRONIZE = 0x00100000
            handle = ctypes.windll.kernel32.OpenProcess(SYNCHRONIZE, False, int(pid))
            if handle:
                ctypes.windll.kernel32.CloseHandle(handle)
                return True
            return False
        except Exception:
            try:
                os.kill(int(pid), 0)
                return True
            except OSError:
                return False
    try:
        os.kill(int(pid), 0)
    except OSError:
        return False
    return True


def process_cmdline(pid: int, platform: str | None = None) -> str | None:
    plat = platform or sys.platform
    if plat.startswith("linux"):
        try:
            return Path(f"/proc/{int(pid)}/cmdline").read_bytes().replace(b"\x00", b" ").decode("utf-8", "replace").strip()
        except OSError:
            return None
    if plat == "win32":
        try:
            r = subprocess.run(
                ["powershell", "-NoProfile", "-Command",
                 f"(Get-CimInstance Win32_Process -Filter 'ProcessId={int(pid)}').CommandLine"],
                capture_output=True, text=True, timeout=8,
            )
            if r.returncode == 0:
                return (r.stdout or "").strip() or None
        except (OSError, subprocess.TimeoutExpired):
            return None
        return None
    try:
        r = subprocess.run(["ps", "-p", str(int(pid)), "-o", "command="], capture_output=True, text=True, timeout=5)
        if r.returncode == 0:
            return (r.stdout or "").strip() or None
    except (OSError, subprocess.TimeoutExpired):
        return None
    return None


def cmdline_is_our_server(cmdline: str | None, app_dir: Path, server_name: str = "server.py") -> bool:
    if not cmdline:
        return False
    norm = cmdline.replace("\\", "/").replace('"', "").replace("'", "")
    app = str(Path(app_dir).resolve()).replace("\\", "/")
    app_raw = str(app_dir).replace("\\", "/")
    has_app = app in norm or app_raw in norm
    has_srv = server_name in norm.replace("\\", "/")
    return has_app and has_srv


def read_state(path: Path = STATE_FILE) -> dict | None:
    try:
        data = json.loads(Path(path).read_text("utf-8"))
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


def write_ui_state(updates: dict) -> None:
    data = {}
    try:
        data = json.loads(UI_STATE.read_text("utf-8"))
        if not isinstance(data, dict):
            data = {}
    except (OSError, ValueError):
        data = {}
    data.update(updates)
    UI_STATE.write_text(json.dumps(data, indent=2) + "\n", "utf-8")


def read_ui_state() -> dict:
    try:
        data = json.loads(UI_STATE.read_text("utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def dashboard_is_up(url: str, timeout: float = 1.5) -> dict | None:
    if not url:
        return None
    u = urlparse(url)
    host = u.hostname or "127.0.0.1"
    port = u.port or 80
    if host not in ("127.0.0.1", "localhost"):
        return None
    try:
        c = http.client.HTTPConnection(host, port, timeout=timeout)
        try:
            c.request("GET", "/api/version", headers={"Host": u.netloc or f"{host}:{port}"})
            r = c.getresponse()
            raw = r.read().decode("utf-8")
            if r.status != 200:
                return None
            data = json.loads(raw)
        finally:
            c.close()
    except (OSError, ValueError, TimeoutError, http.client.HTTPException):
        return None
    if not isinstance(data, dict) or "version" not in data:
        return None
    if data.get("app") not in (None, "ideas-dashboard"):
        return None
    return data


def running_instance(app_dir: Path = APP_DIR, state_path: Path = STATE_FILE) -> dict | None:
    st = read_state(state_path)
    if not st:
        return None
    url = st.get("url") or (f"http://127.0.0.1:{st['port']}/" if st.get("port") else "")
    up = dashboard_is_up(url) if url else None
    pid = st.get("pid")
    ours = pid_is_running(int(pid)) and cmdline_is_our_server(process_cmdline(int(pid)), app_dir) if pid else False
    if ours or up:
        if up is not None:
            st = dict(st)
            st["version"] = up.get("version")
        return st
    return None


def port_holder(port: int) -> str | None:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        try:
            s.bind(("127.0.0.1", port))
            return None
        except OSError:
            pass
    url = f"http://127.0.0.1:{port}/"
    return "ours" if dashboard_is_up(url) else "other"


def pick_port(preferred: int | None = None) -> int:
    cands = [preferred] if preferred else list(PORT_RANGE)
    for p in cands:
        if port_holder(p) is None:
            return p
    raise SystemExit("No free port in 8765-8799. Stop the other program using those ports, or pass --port.")


def can_auto_open(environ: dict | None = None, platform: str | None = None) -> tuple[bool, str]:
    env = environ if environ is not None else os.environ
    plat = platform or sys.platform
    if env.get("IDEAS_DASHBOARD_NO_OPEN") in ("1", "true", "yes"):
        return False, "auto-open disabled (IDEAS_DASHBOARD_NO_OPEN)"
    if plat.startswith("linux") and not (env.get("DISPLAY") or env.get("WAYLAND_DISPLAY")):
        return False, "no graphical display; open the URL in a browser yourself"
    return True, "ok"


def open_browser(url: str, platform: str | None = None) -> tuple[bool, str]:
    plat = platform or sys.platform
    try:
        if plat == "darwin":
            subprocess.run(["open", url], check=False, timeout=10)
            return True, "opened with macOS open"
        if plat == "win32":
            os.startfile(url)
            return True, "opened with Windows start"
        opener = shutil.which("xdg-open")
        if not opener:
            return False, "xdg-open is not available"
        subprocess.run([opener, url], check=False, timeout=10, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return True, "opened with xdg-open"
    except Exception as e:
        return False, f"could not open a browser ({type(e).__name__})"


def first_open_policy(force_open: bool, no_open: bool, url: str, already_running: bool) -> str:
    if no_open and not force_open:
        return f"Dashboard URL: {url}\nA browser was not opened (--no-open)."
    if already_running and not force_open:
        return (f"Already running at {url}\n"
                "Reload the existing Ideas Dashboard tab if it is still open. "
                "A new tab was not opened. Use `python3 launch.py open` if you need one.")
    ui = read_ui_state()
    opened_before = bool(ui.get("browser_opened"))
    if opened_before and not force_open:
        return (f"Running at {url}\n"
                "Reload the existing Ideas Dashboard tab. A new tab was not opened "
                "(the first start already opened one). Use `python3 launch.py open` if you need one.")
    ok, reason = can_auto_open()
    if not ok and not force_open:
        return f"Running at {url}\nA browser was not opened: {reason}."
    did, how = open_browser(url)
    if did:
        write_ui_state({"browser_opened": True, "last_open": datetime.now().astimezone().isoformat(timespec="seconds")})
        return f"Running at {url}\nOpened the dashboard in your browser ({how}). Later starts will not open another tab; reload this one."
    return f"Running at {url}\nCould not open a browser: {how}. Open the URL yourself."


def _has_module(name: str) -> bool:
    try:
        __import__(name)
        return True
    except ImportError:
        return False


def font_report() -> dict:
    try:
        import share
        paths = share.discovered_fonts()
        return {"usable": bool(paths.get("regular")), "regular": paths.get("regular") or [], "notes": paths.get("notes") or ""}
    except Exception as e:
        return {"usable": False, "regular": [], "notes": f"font check failed ({type(e).__name__})"}


def check_deps(app_dir: Path = APP_DIR) -> list[tuple[str, bool, str]]:
    rows = []
    ok, msg = python_ok()
    rows.append(("python", ok, msg if ok else f"{msg}: Python 3.10 or later is required"))
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.bind(("127.0.0.1", 0))
        rows.append(("loopback", True, "can bind 127.0.0.1 (the dashboard only listens on this computer)"))
    except OSError as e:
        rows.append(("loopback", False, f"cannot bind 127.0.0.1: {e}"))
    if _has_module("PIL"):
        rows.append(("pillow", True, "Pillow is installed (auto covers)"))
    else:
        rows.append(("pillow", False, "Pillow is not installed (optional). The dashboard and Share run without it; auto covers need: python3 -m pip install Pillow"))
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg:
        rows.append(("ffmpeg", True, f"ffmpeg at {ffmpeg} (optional, used for video-frame covers)"))
    else:
        rows.append(("ffmpeg", False, "ffmpeg is not on PATH (optional; video covers will be skipped)"))
    fonts = font_report()
    if fonts["usable"]:
        rows.append(("fonts", True, "found a usable system font (only used by the optional PNG helper; shared cards use the recipient's own fonts)"))
    else:
        rows.append(("fonts", False, "no preferred system font found (not needed for Share: cards use the recipient's own fonts). " + (fonts["notes"] or "Install DejaVu, Arial, or Noto Sans for better text.")))
    own = ow.load_owner(app_dir)
    if own["configured"]:
        root = ow.resolve_ideas_root(app_dir, own)
        cur = ow.cards_path(root, own.get("current_dirname"))
        rows.append(("owner", True, f"{own['display_name']} · ideas store: {root} · cards folder: {cur.name}"))
        rows.append(("ideas_store", cur.is_dir(), f"{cur}" + ("" if cur.is_dir() else " (missing, run setup)")))
    else:
        rows.append(("owner", False, "Not set up yet. Run: python3 launch.py setup --display-name \"Your Name\""))
    return rows


def print_check(rows: list[tuple[str, bool, str]]) -> int:
    required = {"python", "loopback"}
    setup_needed = {"owner", "ideas_store"}
    hard_fail = False
    for key, ok, msg in rows:
        mark = "OK" if ok else ("!!" if key in required else "--")
        print(f"  [{mark}] {msg}")
        if not ok and key in required:
            hard_fail = True
    if hard_fail:
        return 1
    return 0


def cmd_setup(a) -> int:
    name = (a.display_name or "").strip()
    if not name:
        print("Please pass --display-name \"Your Name\".")
        return 2
    try:
        own = ow.bootstrap(
            APP_DIR,
            display_name=name,
            short_name=a.short_name,
            possessive=a.possessive,
            ideas_root=a.ideas_root,
            current_dirname=a.current_dirname,
            migrate_existing=a.migrate_existing,
        )
    except (ValueError, FileNotFoundError) as e:
        print(e)
        return 1
    root = ow.resolve_ideas_root(APP_DIR, own)
    cur = ow.cards_path(root, own.get("current_dirname"))
    print(f"Owner: {own['display_name']}")
    print(f"Ideas folder: {cur}")
    print("That folder is empty except for a short README. Add markdown files there, or run:")
    print("  python3 launch.py new-card --title \"My first idea\"")
    print()
    rows = check_deps(APP_DIR)
    print("Checks:")
    print_check(rows)
    if a.desktop:
        import install_launcher
        print()
        install_launcher.install(desktop=True, app_dir=APP_DIR)
    else:
        print("\nOptional desktop shortcut:  python3 launch.py setup --display-name \"...\" --desktop")
        print("(or: python3 install_launcher.py --desktop)")
    print("\nStart the dashboard:  python3 launch.py start")
    return 0


def slugify(title: str) -> str:
    s = re_slug(title)
    return s or "idea"


def re_slug(title: str) -> str:
    import re, unicodedata
    s = unicodedata.normalize("NFKD", title).encode("ascii", "ignore").decode()
    s = re.sub(r"[^A-Za-z0-9]+", "-", s).strip("-").lower()[:50].strip("-")
    return s


def cmd_new_card(a) -> int:
    own = ow.load_owner(APP_DIR)
    if not own["configured"] and not a.allow_unconfigured:
        print("Run setup first:  python3 launch.py setup --display-name \"Your Name\"")
        return 2
    root = ow.resolve_ideas_root(APP_DIR, own)
    current = ow.cards_path(root, own.get("current_dirname"))
    current.mkdir(parents=True, exist_ok=True)
    title = " ".join((a.title or "").split())
    if not title:
        print("Pass --title \"Your idea title\".")
        return 2
    category = (a.category or "Inbox").strip() or "Inbox"
    folder = current / category
    folder.mkdir(parents=True, exist_ok=True)
    now = datetime.now()
    fname = f"{now.strftime('%m-%d-%Y')}-{slugify(title)}.md"
    dest = folder / fname
    if dest.exists() and not a.force:
        print(f"Already exists: {dest}")
        return 1
    body = (
        f"# {title}\n\n"
        f"- **Date:** {now.month}/{now.day}/{now.year}\n"
        f"- **Status:** new\n"
        f"- **Category:** {category.lower()}\n"
        f"- **Tags:**\n\n"
        f"## Summary\n\n\n"
        f"## Source gist\n\n"
    )
    dest.write_text(body, "utf-8")
    print(f"Wrote {dest}")
    print("Reload the dashboard, or click Refresh from files, to see it.")
    return 0


def spawn_server(port: int, root: Path, state_path: Path) -> subprocess.Popen:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    log = open(LOG_FILE, "a", encoding="utf-8")
    cmd = [server_python(), str(SERVER), "--root", str(root), "--port", str(port), "--state-file", str(state_path)]
    kw = dict(cwd=str(APP_DIR), stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL)
    if sys.platform == "win32":
        flags = 0
        flags |= 0x00000200
        kw["creationflags"] = flags
        kw["close_fds"] = True
    else:
        kw["start_new_session"] = True
        kw["close_fds"] = True
    return subprocess.Popen(cmd, **kw)


def wait_for_state(pid: int, state_path: Path, timeout: float = 8.0) -> dict | None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        st = read_state(state_path)
        if st and st.get("pid") == pid and dashboard_is_up(st.get("url") or ""):
            return st
        if not pid_is_running(pid):
            return None
        time.sleep(0.15)
    return read_state(state_path)


def chrome_installed() -> bool:
    for base in (Path("/Applications"), Path.home() / "Applications"):
        if (base / "Google Chrome.app").is_dir():
            return True
    finder = shutil.which("mdfind")
    if not finder:
        return False
    try:
        r = subprocess.run([finder, "kMDItemCFBundleIdentifier == 'com.google.Chrome'"],
                           capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return bool(r.stdout.strip())


def present_dashboard(a, url: str, already_running: bool) -> int:
    """Bring the dashboard tab forward in Chrome on macOS, or open one if none exists."""
    if not getattr(a, "show_tab", False) or a.no_open or sys.platform != "darwin":
        print(first_open_policy(bool(a.open), bool(a.no_open), url, already_running))
        return 0
    url = url.rstrip("/") + "/"
    if not chrome_installed():
        did, how = open_browser(url)
        print(f"Running at {url}\n" + (f"Opened the dashboard ({how})." if did else f"Could not open a browser: {how}."))
        return 0 if did else 1
    alias = url.replace("://127.0.0.1:", "://localhost:", 1)
    try:
        result = subprocess.run(
            ["osascript", str(APP_DIR / "show_dashboard.applescript"), url, alias],
            capture_output=True, text=True, timeout=120,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        print(f"Dashboard is running at {url}. Could not show its tab: {exc}")
        return 1
    if result.returncode:
        print(f"Dashboard is running at {url}. Chrome tab selection failed: {result.stderr.strip()}")
        if "-1743" in result.stderr:
            print("Allow it in System Settings > Privacy & Security > Automation > Ideas Dashboard > Google Chrome.")
        return 1
    print(result.stdout.strip())
    return 0


def cmd_start(a) -> int:
    if not SERVER.is_file():
        print(f"server.py is missing from {APP_DIR}")
        return 1
    existing = running_instance(APP_DIR, STATE_FILE)
    if existing:
        return present_dashboard(a, existing["url"], already_running=True)
    own = ow.load_owner(APP_DIR)
    if not own["configured"] and not a.allow_unconfigured:
        print("The dashboard is not set up yet. Run:")
        print("  python3 launch.py setup --display-name \"Your Name\"")
        print("Then start it with:  python3 launch.py start")
        return 2
    root = Path(a.root) if a.root else ow.resolve_ideas_root(APP_DIR, own)
    if not root.is_dir():
        print(f"Ideas folder does not exist: {root}")
        print("Run setup, or pass --root to an existing ideas store.")
        return 1
    preferred = a.port if a.port else (DEFAULT_FIXED_PORT if a.fixed_port else None)
    if preferred:
        holder = port_holder(preferred)
        if holder == "ours":
            url = f"http://127.0.0.1:{preferred}/"
            return present_dashboard(a, url, already_running=True)
        if holder == "other":
            print(f"Port {preferred} is in use by another program, so the dashboard was not started.")
            print("Close that program, or run:  python3 launch.py start    (picks a free port)")
            return 1
        port = preferred
    else:
        port = pick_port(None)
    proc = spawn_server(port, root, STATE_FILE)
    st = wait_for_state(proc.pid, STATE_FILE)
    if not st or not dashboard_is_up(st.get("url") or f"http://127.0.0.1:{port}/"):
        print("The dashboard did not start. Last lines of logs/server.log:")
        try:
            lines = LOG_FILE.read_text("utf-8", "replace").splitlines()[-20:]
            print("\n".join(lines) or "(log empty)")
        except OSError:
            print("(no log)")
        return 1
    url = st["url"]
    print(f"(pid {st.get('pid')})")
    return present_dashboard(a, url, already_running=False)


def cmd_stop(a) -> int:
    st = read_state(STATE_FILE)
    if not st or not st.get("pid"):
        print("Not running")
        return 0
    pid = int(st["pid"])
    ours = pid_is_running(pid) and cmdline_is_our_server(process_cmdline(pid), APP_DIR)
    if not ours:
        url = st.get("url") or ""
        if dashboard_is_up(url):
            print(f"A dashboard is still answering at {url}, but the saved pid {pid} is not this app's server.")
            print("Not stopping it automatically. Close it from that process, or reboot if it is stuck.")
            return 1
        print("Not running")
        return 0
    try:
        if sys.platform == "win32":
            subprocess.run(["taskkill", "/PID", str(pid)], check=False, capture_output=True, timeout=8)
        else:
            os.kill(pid, 15)
    except OSError as e:
        print(f"Could not stop pid {pid}: {e}")
        return 1
    for _ in range(30):
        if not pid_is_running(pid):
            time.sleep(0.15)
            print(f"Stopped pid {pid}")
            return 0
        time.sleep(0.1)
    try:
        if sys.platform == "win32":
            subprocess.run(["taskkill", "/PID", str(pid), "/F"], check=False, capture_output=True, timeout=8)
        else:
            os.kill(pid, 9)
    except OSError:
        pass
    if pid_is_running(pid):
        print(f"pid {pid} is still running; it was not forced beyond a scoped stop attempt.")
        return 1
    print(f"Stopped pid {pid}")
    return 0


def cmd_status(a) -> int:
    st = running_instance(APP_DIR, STATE_FILE)
    if st:
        print(f"Running: {st.get('url')} (pid {st.get('pid')})")
        return 0
    print("Not running")
    return 1


def cmd_open(a) -> int:
    st = running_instance(APP_DIR, STATE_FILE)
    if not st:
        print("The dashboard is not running. Start it first:  python3 launch.py start")
        return 1
    did, how = open_browser(st["url"])
    if did:
        write_ui_state({"browser_opened": True, "last_open": datetime.now().astimezone().isoformat(timespec="seconds")})
        print(f"Opened {st['url']} ({how})")
        return 0
    print(f"Could not open a browser: {how}\nOpen this URL yourself: {st['url']}")
    return 1


def cmd_check(a) -> int:
    print("Ideas Dashboard checks")
    rows = check_deps(APP_DIR)
    rc = print_check(rows)
    own = ow.load_owner(APP_DIR)
    if not own["configured"]:
        print("\nSet up the dashboard (creates an empty ideas folder):")
        print("  python3 launch.py setup --display-name \"Your Name\"")
    return rc


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Set up and run the local Ideas Dashboard (macOS, Windows, Linux).")
    sub = ap.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("setup", help="first-run: owner settings, empty ideas folder, dependency check")
    s.add_argument("--display-name", required=False, help="your name as it should appear on handoff briefs")
    s.add_argument("--short-name", help="first name or short form (default: first word of display name)")
    s.add_argument("--possessive", help="override possessive form, e.g. Ada's")
    s.add_argument("--ideas-root", help="ideas store path (relative to this folder or absolute). Default: ./ideas")
    s.add_argument("--current-dirname", help="subfolder of the ideas store that holds current cards. New install default: current. With --migrate-existing, omit this to use the ideas-root folder itself")
    s.add_argument("--migrate-existing", action="store_true",
                   help="adopt the existing store at --ideas-root without adding files; still requires --display-name")
    s.add_argument("--desktop", action="store_true", help="also install a desktop / applications shortcut")

    n = sub.add_parser("new-card", help="write a new markdown idea file into your ideas folder")
    n.add_argument("--title", required=False)
    n.add_argument("--category", default="Inbox")
    n.add_argument("--force", action="store_true")
    n.add_argument("--allow-unconfigured", action="store_true")

    st = sub.add_parser("start", help="start (or reuse) the local server")
    st.add_argument("--port", type=int, default=0)
    st.add_argument("--root", help="override ideas store path for this start only")
    st.add_argument("--no-open", action="store_true", help="never open a browser")
    st.add_argument("--open", action="store_true", dest="open", help="open a browser tab even if one was opened before")
    st.add_argument("--fixed-port", action="store_true", help=f"use port {DEFAULT_FIXED_PORT} (desktop shortcuts do this)")
    st.add_argument("--allow-unconfigured", action="store_true")
    st.add_argument("--show-tab", action="store_true", help="macOS: bring the dashboard tab forward in Google Chrome, or open one")

    sub.add_parser("stop", help="stop the dashboard server")
    sub.add_parser("status", help="print the local URL if the dashboard is running")
    sub.add_parser("open", help="open the running dashboard in a browser (explicit)")
    sub.add_parser("check", help="dependency and setup checks")

    a = ap.parse_args(argv)
    cmds = {
        "setup": cmd_setup, "new-card": cmd_new_card, "start": cmd_start,
        "stop": cmd_stop, "status": cmd_status, "open": cmd_open, "check": cmd_check,
    }
    return cmds[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())
