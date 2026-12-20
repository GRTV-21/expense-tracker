"""Phone screenshots for the README, taken from the synthetic test world (no real data).

Starts app/testing/server.py on a free port, rebuilds the five synthetic people, signs in
as several of them in a phone-sized Chromium and saves PNGs to docs/screenshots/.

Run from the project root (needs the e2e extras: pip install -e .[dev,e2e]):
    python scripts/take_screenshots.py
"""

from __future__ import annotations

import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs" / "screenshots"

# (file name, synthetic person, path, theme)
SHOTS = [
    ("home", "ana", "/", "light"),
    ("movements", "carla", "/transactions", "light"),
    ("budget", "diego", "/budget", "light"),
    ("add", "ana", "/transactions/new", "light"),
    ("home-dark", "bruno", "/", "dark"),
]


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _wait(url: str, proc: subprocess.Popen) -> None:
    deadline = time.monotonic() + 60
    while True:
        try:
            with urllib.request.urlopen(url + "/__e2e__/health", timeout=2):
                return
        except OSError:
            if proc.poll() is not None or time.monotonic() > deadline:
                raise RuntimeError("the test server didn't start")
            time.sleep(0.3)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    port = _free_port()
    url = f"http://127.0.0.1:{port}"
    # Windows may still hold the SQLite file for a moment after the server stops.
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as data_dir:
        env = {**os.environ, "E2E_DATA_DIR": data_dir, "PYTHONUNBUFFERED": "1"}
        proc = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "app.testing.server:app", "--host", "127.0.0.1", "--port", str(port)],
            cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        try:
            _wait(url, proc)
            urllib.request.urlopen(urllib.request.Request(url + "/__e2e__/reset", method="POST"), timeout=60)
            with sync_playwright() as pw:
                browser = pw.chromium.launch()
                for name, who, path, theme in SHOTS:
                    context = browser.new_context(
                        viewport={"width": 390, "height": 844}, device_scale_factor=2,
                        is_mobile=True, has_touch=True, color_scheme=theme, locale="es-PE",
                    )
                    page = context.new_page()
                    page.goto(f"{url}/__e2e__/login/{who}")
                    page.goto(url + path)
                    page.wait_for_load_state("networkidle")
                    page.screenshot(path=OUT / f"{name}.png")
                    context.close()
                    print(f"saved docs/screenshots/{name}.png ({who} {path}, {theme})")
                browser.close()
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()


if __name__ == "__main__":
    main()
