#!/bin/bash
# SessionStart hook — Bamendjou.
#
# Two jobs, both learned the hard way:
#   1. Install dependencies. `backend/.venv` and `frontend/node_modules` are
#      gitignored, so a fresh remote container has neither and a session burns
#      its first minutes rebuilding them before it can run a single test.
#   2. Print the project state and FAIL LOUDLY on drift. Kenneth works across
#      two Claude accounts and many sessions; without one authoritative,
#      code-verified state file, each session re-derives the big picture and
#      gets it subtly wrong. `scripts/state.py` is that file's enforcer.
set -uo pipefail

cd "${CLAUDE_PROJECT_DIR:-$(dirname "$0")/../..}" || exit 0

# Being on PATH does not prove an interpreter works: on Windows `python3` is the
# Microsoft Store stub, which prints "Python was not found" and exits 49. So each
# candidate is RUN. first_python <python-expression> <candidate>... prints the
# first candidate that runs and satisfies the expression, else returns 1.
first_python() {
  local check=$1 candidate
  shift
  for candidate in "$@"; do
    if "$candidate" -c "import sys; sys.exit(not ($check))" >/dev/null 2>&1; then
      echo "$candidate"
      return 0
    fi
  done
  return 1
}

# Windows Python defaults to cp1252 for piped output and for text read from git.
# One "→" or "←" in a claim, state entry or commit subject can then crash a
# script, which would read below as drift. UTF-8 mode covers both directions;
# PYTHONIOENCODING also overrides any stream encoding already in the environment.
export PYTHONUTF8=1 PYTHONIOENCODING=utf-8

# Dependency install is remote-only: on Kenneth's own machine these already
# exist and a reinstall would be pure latency.
if [ "${CLAUDE_CODE_REMOTE:-}" = "true" ]; then
  if [ ! -x backend/.venv/bin/python ]; then
    # Python 3.11 is pinned (.python-version, AGENTS.md "Backend runtime"), so
    # no other version may build the backend venv.
    if venv_python=$(first_python 'sys.version_info[:2] == (3, 11)' python3 python3.11 python); then
      echo "[session-start] creating backend venv…"
      "$venv_python" -m venv backend/.venv >/dev/null 2>&1
      backend/.venv/bin/pip install -q --disable-pip-version-check \
        -r backend/requirements.txt >/dev/null 2>&1 \
        && echo "[session-start] backend deps installed" \
        || echo "[session-start] WARNING: backend pip install failed — run it by hand"
    else
      echo "[session-start] WARNING: no working Python 3.11 found — backend venv not created"
    fi
  fi
  if [ ! -d frontend/node_modules ]; then
    echo "[session-start] installing frontend deps…"
    (cd frontend && npm install --no-audit --no-fund >/dev/null 2>&1) \
      && echo "[session-start] frontend deps installed" \
      || echo "[session-start] WARNING: npm install failed — run it by hand"
  fi
fi

# The repo scripts are stdlib only, so any working Python 3 will do. Without one,
# say that they did not run: that is not the same as drift.
if ! python_cmd=$(first_python 'sys.version_info[0] == 3' python3 python); then
  echo "[session-start] WARNING: no working Python 3 found (tried python3, python)."
  echo "[session-start]    Task claims and project state were NOT checked."
  exit 0
fi

# Who is working on what right now. Printed first so it lands in the visible
# preview. Never fails the hook.
if [ -f scripts/claim.py ]; then
  "$python_cmd" scripts/claim.py list --quiet
fi

# Always print the state, local or remote: a SHORT brief (under 2 KB), not the
# table. The brief still runs every probe over the live file AND its archive, so
# a non-zero exit means a declared status disagrees with the code - surfaced,
# never swallowed. Full table: `python scripts/state.py` (add --all for the
# archived entries).
if [ -f scripts/state.py ]; then
  "$python_cmd" scripts/state.py --brief || {
    echo ""
    echo "[session-start] ^^ STATE DRIFT. Reconcile docs/superpowers/PROJECT_STATE.json"
    echo "[session-start]    (and its archive) with the code before trusting any status claim in it."
  }
fi

exit 0
