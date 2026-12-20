"""The test-only sign-in must never reach the real app."""

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_real_app_never_loads_the_e2e_server():
    # A fresh interpreter: other tests in this run can't have imported app.testing already.
    code = (
        "import sys, app.main as m;"
        "print(any(n.startswith('app.testing') for n in sys.modules));"
        "print(any(getattr(r, 'path', '').startswith('/__e2e__') for r in m.app.routes))"
    )
    out = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True, check=True)
    assert out.stdout.split() == ["False", "False"]


def test_e2e_sign_in_refuses_requests_from_other_machines(tmp_path):
    code = (
        "from fastapi.testclient import TestClient;"
        "from app.testing.server import app;"
        "c = TestClient(app);"  # TestClient's client host is 'testclient', not loopback
        "print(c.get('/__e2e__/login/ana', follow_redirects=False).status_code,"
        " c.post('/__e2e__/reset').status_code)"
    )
    env = {**os.environ, "E2E_DATA_DIR": str(tmp_path)}
    out = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True, env=env, check=True)
    assert out.stdout.split() == ["404", "404"]
