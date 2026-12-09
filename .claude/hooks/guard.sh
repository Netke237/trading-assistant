#!/bin/bash
# PreToolUse hook: runs .claude/hooks/guard.py (the hard blocks) with the first
# Python that actually runs. On Windows `python3` is often the Microsoft Store
# stub (exit 49 / 9009), so a candidate that neither allows (0) nor blocks (2)
# is skipped and the next one tried. If no Python runs, the hook warns and lets
# the call through; the permissions.deny rules in settings.json still apply.
INPUT=$(cat)
HOOK_DIR="$(cd "$(dirname "$0")" && pwd)"
export PYTHONUTF8=1 PYTHONIOENCODING=utf-8
for candidate in python3 python py; do
  command -v "$candidate" >/dev/null 2>&1 || continue
  err=$(printf '%s' "$INPUT" | "$candidate" "$HOOK_DIR/guard.py" 2>&1 >/dev/null)
  rc=$?
  if [ "$rc" -eq 0 ] || [ "$rc" -eq 2 ]; then
    [ -n "$err" ] && printf '%s
' "$err" >&2
    exit "$rc"
  fi
done
echo "guard.sh: no working Python found; hard-block hook not applied" >&2
exit 1
