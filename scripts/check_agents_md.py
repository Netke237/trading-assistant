"""CI check: AGENTS.md is the single source of agent instructions.

Fails (exit 1) when any of these breaks:
  1. CLAUDE.md starts with the line `@AGENTS.md`, so Claude reads AGENTS.md.
  2. No sentence of CLAUDE.md is repeated in AGENTS.md. Copies drift apart, and
     then two agents follow two different rules.
  3. CLAUDE.md stays short (MAX_CLAUDE_LINES): it holds Claude-only lines, nothing else.
  4. `.claude/skills/` holds no files. Skills come from Kenneth's claude.ai account;
     the audit procedure is plain files in docs/agents/audit/.

Run from the repo root: python scripts/check_agents_md.py
Standard library only, so CI needs no install step.
"""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MAX_CLAUDE_LINES = 40
# Shorter fragments ("Never copy its lines here.") may repeat by chance; a sentence
# this long that appears in both files is a copy.
MIN_SENTENCE_CHARS = 40


def normalise(text):
    """Lower case, markdown emphasis and list markers removed, spaces collapsed."""
    text = re.sub(r"[*_`>#]", "", text)
    text = re.sub(r"^\s*[-+]\s+", "", text, flags=re.M)
    return re.sub(r"\s+", " ", text).strip().lower()


def sentences(text):
    """Sentences of `text`, split at ., ! or ? followed by a space or the line end."""
    out = []
    for line in text.splitlines():
        out.extend(re.split(r"(?<=[.!?])\s+", line))
    return out


def main():
    errors = []
    claude_path, agents_path = ROOT / "CLAUDE.md", ROOT / "AGENTS.md"
    if not agents_path.is_file():
        errors.append("AGENTS.md is missing")
    if not claude_path.is_file():
        errors.append("CLAUDE.md is missing")
    if errors:
        return report(errors)

    claude = claude_path.read_text(encoding="utf-8")
    agents = agents_path.read_text(encoding="utf-8")

    first = next((l.strip() for l in claude.splitlines() if l.strip()), "")
    if first != "@AGENTS.md":
        errors.append(f"CLAUDE.md must start with the line '@AGENTS.md' (found: {first!r})")

    n_lines = len(claude.splitlines())
    if n_lines > MAX_CLAUDE_LINES:
        errors.append(f"CLAUDE.md has {n_lines} lines (limit {MAX_CLAUDE_LINES}); "
                      "rules for every agent belong in AGENTS.md")

    agents_norm = normalise(agents)
    for s in sentences(claude):
        norm = normalise(s)
        if len(norm) >= MIN_SENTENCE_CHARS and norm in agents_norm:
            errors.append(f"CLAUDE.md repeats AGENTS.md: {s.strip()[:100]!r}")

    skills = ROOT / ".claude" / "skills"
    if skills.exists():
        files = sorted(p.relative_to(ROOT).as_posix() for p in skills.rglob("*") if p.is_file())
        if files:
            errors.append(".claude/skills/ must stay empty (skills come from the claude.ai "
                          "account; the audit procedure is in docs/agents/audit/): "
                          + ", ".join(files[:5]))

    return report(errors)


def report(errors):
    if errors:
        for e in errors:
            print(f"FAIL  {e}")
        return 1
    print("ok    CLAUDE.md imports AGENTS.md, repeats none of it, and .claude/skills/ is empty")
    return 0


if __name__ == "__main__":
    sys.exit(main())
