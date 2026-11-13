#!/usr/bin/env python3
"""Configure the handoff webhook."""
import argparse
import getpass
import json
import os
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import handoff as hq

CONFIG = Path(os.environ.get("IDEAS_WEBHOOK_CONFIG") or (HERE / "webhook-config.json"))


def write_config(url: str, key: str, replace: bool) -> None:
    err = hq.validate_config({"url": url, "key": key})
    if err:
        sys.exit(f"Not saved: {err}.")
    if CONFIG.exists() and not replace:
        sys.exit("webhook-config.json already exists. Re-run with --replace to back it up and replace it.")
    os.umask(0o077)
    if CONFIG.exists():
        bak = CONFIG.with_name(f"webhook-config.json.bak-{time.strftime('%Y%m%d-%H%M%S')}")
        os.replace(CONFIG, bak)
        os.chmod(bak, 0o600)
    tmp = CONFIG.with_name(f".webhook-config.{os.getpid()}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump({"url": url.strip(), "key": key}, f)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, CONFIG)
    os.chmod(CONFIG, 0o600)
    print("Saved webhook-config.json (mode 600). Values not shown.")


def main():
    ap = argparse.ArgumentParser()
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--status", action="store_true")
    g.add_argument("--set", action="store_true")
    g.add_argument("--probe", action="store_true")
    ap.add_argument("--url")
    ap.add_argument("--key-stdin", action="store_true")
    ap.add_argument("--replace", action="store_true")
    a = ap.parse_args()
    if a.status:
        cfg, reason = hq.load_webhook_config(CONFIG)
        print(reason)
        return
    if a.set:
        url = a.url or input("Webhook URL from the routine panel: ").strip()
        key = sys.stdin.readline().strip() if a.key_stdin else getpass.getpass("Sender key (hidden): ").strip()
        write_config(url, key, a.replace)
        return
    cfg, reason = hq.load_webhook_config(CONFIG)
    if cfg is None:
        sys.exit(f"Probe not sent: {reason}.")
    res = hq.notify_webhook(cfg, {"action": "noop"})
    print(f"Probe (single attempt): HTTP {res['http_status']}" + ("" if res["ok"] else f" · {res['error']}"))
    sys.exit(0 if res["ok"] else 1)


if __name__ == "__main__":
    main()
