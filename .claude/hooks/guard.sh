#!/bin/bash
# PreToolUse hook for the Bash and PowerShell tools: runs .claude/hooks/guard.py
# (the hard blocks) with the first Python that actually runs. On Windows
# `python3` is often the Microsoft Store stub (exit 49 / 9009, about 4 s), so
# Windows tries `python` and `py` first. A candidate that neither allows (0)
# nor blocks (2) is skipped and the next one tried. If no Python runs, the hook
# warns and lets the call through; the permissions.deny rules still apply.
INPUT=$(cat)
HOOK_DIR="$(cd "$(dirname "$0")" && pwd)"
export PYTHONUTF8=1 PYTHONIOENCODING=utf-8
case "${OSTYPE:-}" in
  msys*|cygwin*|win32*) CANDIDATES="python py python3" ;;
  *) CANDIDATES="python3 python" ;;
esac
for candidate in $CANDIDATES; do
  command -v "$candidate" >/dev/null 2>&1 || continue
  err=$(printf '%s' "$INPUT" | "$candidate" -I -S "$HOOK_DIR/guard.py" 2>&1 >/dev/null)
  rc=$?
  if [ "$rc" -eq 0 ] || [ "$rc" -eq 2 ]; then
    [ -n "$err" ] && printf '%s\n' "$err" >&2
    exit "$rc"
  fi
done
echo "guard.sh: no working Python found; hard-block hook not applied" >&2
exit 1
