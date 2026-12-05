"""TEST-DOTENV-ISOLATION: the developer's .env must not reach the test suite.

A copy of the backend, with the real tests/conftest.py, is placed in a temp
"checkout" and a .env full of mobile variables is put (a) above the checkout,
where load_dotenv()'s parent search finds it, as from a worktree under
.claude/worktrees/, and (b) in the working directory, which Settings reads by
itself. pytest then runs there as a subprocess.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

_BACKEND = Path(__file__).resolve().parents[1]

# Made-up values. The empty secret is what makes the guard refuse to start.
_DOTENV = """\
MOBILE_EDGE_SECRET=
MOBILE_API_HOST=api.example.test
WEBAUTHN_RP_ID=example.test
WEBAUTHN_ORIGIN=https://example.test
DOTENV_PROBE=leaked
"""

_PROBE = """\
import os
import subprocess
import sys

_CHECK = (
    "import os, app.main; "
    "from app.config import get_settings, mobile_settings_present; "
    "assert 'DOTENV_PROBE' not in os.environ; "
    "assert not mobile_settings_present(get_settings())"
)


def test_no_dotenv_in_this_process():
    exec(_CHECK, {})


def test_no_dotenv_in_a_child_process():
    if os.environ.get("PROBE_CHILD") != "1":
        return
    done = subprocess.run([sys.executable, "-c", _CHECK], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr[-2000:]
"""


def _checkout(root: Path) -> Path:
    backend = root / "checkout" / "backend"
    shutil.copytree(_BACKEND / "app", backend / "app",
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "*.db", ".env"))
    # config/ holds the developer's secrets beside the shipped files (settings.yaml,
    # its backups, local_credentials.yaml): copy what git tracks and nothing else.
    tracked = subprocess.run(["git", "ls-files", "-z", "config"], cwd=_BACKEND,
                             capture_output=True, text=True, check=True).stdout.split("\0")
    (backend / "config").mkdir()
    (backend / "tests").mkdir()
    for name in [*filter(None, tracked), "tests/__init__.py", "tests/conftest.py", "pytest.ini"]:
        shutil.copy(_BACKEND / name, backend / name)
    (backend / "tests" / "test_probe.py").write_text(_PROBE, encoding="utf-8")
    return backend


# The child-process half applies only to (a): a child still reads ./.env through
# Settings, which no environment variable can switch off.
@pytest.mark.parametrize("where, child", [("above_checkout", "1"), ("working_directory", "0")])
def test_a_dotenv_with_mobile_variables_does_not_reach_the_suite(tmp_path, where, child):
    backend = _checkout(tmp_path)
    target = tmp_path if where == "above_checkout" else backend
    (target / ".env").write_text(_DOTENV, encoding="utf-8")

    # A plain developer shell: none of the pins this run's conftest has set.
    env = {k: v for k, v in os.environ.items()
           if k not in ("PYTHON_DOTENV_DISABLED", "DATABASE_URL", "PYTHONPATH", "PYTEST_ADDOPTS", "DOTENV_PROBE")
           and not k.startswith(("MOBILE_", "WEBAUTHN_", "BAMENDJOU_"))}
    env["PROBE_CHILD"] = child
    done = subprocess.run(
        [sys.executable, "-m", "pytest", "tests/test_probe.py", "-q", "-p", "no:cacheprovider"],
        cwd=backend, env=env, capture_output=True, text=True, timeout=300,
    )
    assert done.returncode == 0, done.stdout[-3000:] + done.stderr[-2000:]
    assert "2 passed" in done.stdout
