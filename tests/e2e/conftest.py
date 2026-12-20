"""End-to-end tests: a real browser (Playwright) against the test server.

The server is app/testing/server.py: five synthetic people, a fake mailbox, no Google.
It starts once per run; before every test the five people are rebuilt from scratch.

Run (from the project root):
    pytest -m e2e                                   # Chromium, desktop
    pytest -m e2e --device "Pixel 7"                # Android phone
    pytest -m e2e --browser webkit --device "iPhone 14"   # iPhone (Safari's engine)
Add --headed to watch, --tracing retain-on-failure to keep a trace of failures.
"""

from __future__ import annotations

import os
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import pytest

pytest.importorskip("playwright", reason="install the e2e extras: pip install -e .[dev,e2e]")

ROOT = Path(__file__).resolve().parents[2]


def pytest_collection_modifyitems(config, items):
    for item in items:
        if "e2e" in Path(str(item.path)).parts:
            item.add_marker(pytest.mark.e2e)


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="session")
def base_url(tmp_path_factory):
    """Start the test server; pytest-playwright resolves page.goto("/...") against it."""
    port = int(os.getenv("E2E_PORT") or _free_port())
    data_dir = tmp_path_factory.mktemp("e2e-data")
    log = open(data_dir / "server.log", "w", encoding="utf-8")
    env = {**os.environ, "E2E_DATA_DIR": str(data_dir), "PYTHONUNBUFFERED": "1"}
    proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app.testing.server:app", "--host", "127.0.0.1", "--port", str(port)],
        cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT,
    )
    url = f"http://127.0.0.1:{port}"
    deadline = time.monotonic() + 60
    while True:
        try:
            with urllib.request.urlopen(url + "/__e2e__/health", timeout=2):
                break
        except OSError:
            if proc.poll() is not None or time.monotonic() > deadline:
                proc.kill()
                log.close()
                raise RuntimeError("the test server didn't start:\n" + (data_dir / "server.log").read_text("utf-8"))
            time.sleep(0.3)
    yield url
    proc.terminate()
    try:
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        proc.kill()
    log.close()


@pytest.fixture(autouse=True)
def fresh_world(base_url):
    """Every test starts with the five people exactly as personas.py builds them."""
    req = urllib.request.Request(base_url + "/__e2e__/reset", method="POST")
    with urllib.request.urlopen(req, timeout=60) as resp:
        assert resp.status == 200


@pytest.fixture
def login(page):
    """login("ana") signs the browser in as that synthetic person and opens Inicio."""

    def _login(who: str):
        page.goto(f"/__e2e__/login/{who}")
        return page

    return _login
