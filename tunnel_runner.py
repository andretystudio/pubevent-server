"""PubEvent static tunnel runner (ngrok static domain / Cloudflare named tunnel).

Never generates random temporary URLs unless allow_random_quick_tunnel is true.
"""

from __future__ import annotations

import glob
import json
import os
import re
import shutil
import subprocess
import sys
import time

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_FILE = os.path.join(BASE_DIR, "tunnel_config.json")
PUBLIC_URL_FILE = os.path.join(BASE_DIR, "public_url.txt")
LOG_FILE = os.path.join(BASE_DIR, "tunnel.log")
TARGET_URL = os.environ.get("PUBEVENT_LOCAL_URL", "http://127.0.0.1:8899")

CLOUDFLARED_CANDIDATES = [
    r"C:\Program Files (x86)\cloudflared\cloudflared.exe",
    r"C:\Program Files\cloudflared\cloudflared.exe",
    "cloudflared.exe",
    "cloudflared",
]

URL_RE = re.compile(r"https://[a-z0-9-]+\.trycloudflare\.com")


def find_cloudflared() -> str | None:
    for path in CLOUDFLARED_CANDIDATES:
        if os.path.isfile(path):
            return path
    return shutil.which("cloudflared")


def find_ngrok() -> str | None:
    local_app = os.environ.get("LOCALAPPDATA", "")
    patterns = [
        os.path.join(local_app, "Microsoft", "WinGet", "Packages", "Ngrok*", "ngrok.exe"),
        os.path.join(local_app, "Microsoft", "WindowsApps", "ngrok.exe"),
        r"C:\Program Files\ngrok\ngrok.exe",
        r"C:\Program Files (x86)\ngrok\ngrok.exe",
    ]
    for pat in patterns:
        for match in glob.glob(pat):
            if os.path.isfile(match):
                return match
    return shutil.which("ngrok")


def log_line(msg: str) -> None:
    stamp = time.strftime("%Y-%m-%d %H:%M:%S")
    try:
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(f"[{stamp}] {msg}\n")
    except Exception:
        pass
    if sys.stdout is not None:
        try:
            print(msg, flush=True)
        except Exception:
            pass


def write_public_url(url: str) -> None:
    tmp = PUBLIC_URL_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(url.strip())
    os.replace(tmp, PUBLIC_URL_FILE)


def clear_public_url() -> None:
    try:
        if os.path.isfile(PUBLIC_URL_FILE):
            os.remove(PUBLIC_URL_FILE)
    except Exception:
        pass


def load_config() -> dict:
    try:
        if os.path.isfile(CONFIG_FILE):
            with open(CONFIG_FILE, "r", encoding="utf-8-sig") as f:
                data = json.load(f)
            if isinstance(data, dict):
                return data
    except Exception:
        pass
    return {"mode": "ngrok", "allow_random_quick_tunnel": False}


def normalize_domain(raw: str) -> str:
    d = (raw or "").strip()
    d = re.sub(r"^https?://", "", d, flags=re.IGNORECASE)
    return d.split("/")[0].strip()


def run_ngrok(cfg: dict) -> None:
    domain = normalize_domain(cfg.get("ngrok_domain", ""))
    token = (cfg.get("ngrok_authtoken") or "").strip()
    exe = find_ngrok()
    if not exe:
        log_line("ngrok.exe tidak ditemukan.")
        time.sleep(5)
        return
    if not domain:
        clear_public_url()
        time.sleep(3)
        return

    creationflags = 0x08000000 if os.name == "nt" else 0
    if token:
        subprocess.run(
            [exe, "config", "add-authtoken", token],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=creationflags,
        )

    static_url = f"https://{domain}"
    write_public_url(static_url)
    log_line(f"Memulai ngrok static domain -> {static_url} (target {TARGET_URL})")

    proc = subprocess.Popen(
        [exe, "http", TARGET_URL, f"--url={static_url}", "--log=stdout"],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        creationflags=creationflags,
    )
    assert proc.stdout is not None
    for raw_line in proc.stdout:
        line = raw_line.rstrip()
        if line:
            try:
                with open(LOG_FILE, "a", encoding="utf-8") as lf:
                    lf.write(line + "\n")
            except Exception:
                pass
        # Abort immediately if user switched config/domain while running
        latest = load_config()
        if normalize_domain(latest.get("ngrok_domain", "")) != domain or latest.get("mode") != "ngrok":
            proc.terminate()
            break
    code = proc.wait()
    log_line(f"Tunnel ngrok berhenti (exit={code}), mencoba sambung ulang...")
    time.sleep(3)


def run_cloudflare_named(cfg: dict) -> None:
    token = (cfg.get("cloudflare_token") or "").strip()
    domain = normalize_domain(cfg.get("cloudflare_domain", ""))
    exe = find_cloudflared()
    if not exe or not token or not domain:
        clear_public_url()
        time.sleep(3)
        return

    static_url = f"https://{domain}"
    write_public_url(static_url)
    log_line(f"Memulai Cloudflare Named Tunnel -> {static_url}")
    creationflags = 0x08000000 if os.name == "nt" else 0
    proc = subprocess.Popen(
        [exe, "tunnel", "--no-autoupdate", "run", "--token", token],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        creationflags=creationflags,
    )
    assert proc.stdout is not None
    for raw_line in proc.stdout:
        line = raw_line.rstrip()
        if line:
            try:
                with open(LOG_FILE, "a", encoding="utf-8") as lf:
                    lf.write(line + "\n")
            except Exception:
                pass
    code = proc.wait()
    log_line(f"Cloudflare Named Tunnel berhenti (exit={code}), mencoba sambung ulang...")
    time.sleep(3)


def run_quick_tunnel() -> None:
    exe = find_cloudflared()
    if not exe:
        log_line("cloudflared.exe tidak ditemukan.")
        time.sleep(5)
        return
    log_line(f"Memulai Cloudflare Quick Tunnel -> {TARGET_URL}")
    creationflags = 0x08000000 if os.name == "nt" else 0
    proc = subprocess.Popen(
        [exe, "tunnel", "--no-autoupdate", "--url", TARGET_URL],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        creationflags=creationflags,
    )
    assert proc.stdout is not None
    for raw_line in proc.stdout:
        line = raw_line.rstrip()
        if line:
            try:
                with open(LOG_FILE, "a", encoding="utf-8") as lf:
                    lf.write(line + "\n")
            except Exception:
                pass
            m = URL_RE.search(line)
            if m:
                url = m.group(0)
                write_public_url(url)
                log_line(f"PUBLIC_URL={url}")
    proc.wait()
    time.sleep(3)


def main() -> None:
    warned_unconfigured = False
    while True:
        cfg = load_config()
        mode = (cfg.get("mode") or "ngrok").strip()
        if mode == "ngrok" and normalize_domain(cfg.get("ngrok_domain", "")):
            warned_unconfigured = False
            run_ngrok(cfg)
        elif mode == "cloudflare_token" and (cfg.get("cloudflare_token") or "").strip() and normalize_domain(cfg.get("cloudflare_domain", "")):
            warned_unconfigured = False
            run_cloudflare_named(cfg)
        elif cfg.get("allow_random_quick_tunnel") is True:
            warned_unconfigured = False
            run_quick_tunnel()
        else:
            clear_public_url()
            if not warned_unconfigured:
                log_line("Domain tetap belum diisi di tunnel_config.json (mode acak dinonaktifkan). Jalankan Atur_Domain_Tetap_Ngrok.bat untuk mengisi authtoken & static domain ngrok.")
                warned_unconfigured = True
            time.sleep(3)


if __name__ == "__main__":
    main()
