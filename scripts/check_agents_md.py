"""CI check: AGENTS.md is the single source of agent instructions.

Every model's own instruction file (CLAUDE.md, GEMINI.md, Copilot's) only points to
AGENTS.md and adds lines for that tool. This fails (exit 1) when any of these breaks:
  1. CLAUDE.md starts with `@AGENTS.md` and GEMINI.md with `@./AGENTS.md` (each tool's
     import syntax). Copilot's file cannot import, so it must name AGENTS.md.
  2. None of those files repeats a sentence of AGENTS.md. Copies drift apart, and then
     two agents follow two different rules.
  3. Each stays short (MAX_TOOL_FILE_LINES): tool-specific lines only.
  4. No other tool's instruction file (OTHER_TOOL_FILES) appears without being added
     to TOOL_FILES here, so a new tool cannot quietly bring its own rulebook.
  5. `.claude/skills/` holds no files. Skills come from Kenneth's claude.ai account;
     the audit procedure is plain files in docs/agents/audit/.

Run from the repo root: python scripts/check_agents_md.py
Standard library only, so CI needs no install step.
"""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MAX_TOOL_FILE_LINES = 40
# Shorter fragments ("Never copy its lines here.") may repeat by chance; a sentence
# this long that appears in both files is a copy.
MIN_SENTENCE_CHARS = 40

# path -> (must exist, required first line, or None when the file must name AGENTS.md instead)
TOOL_FILES = {
    "CLAUDE.md": (True, "@AGENTS.md"),
    "GEMINI.md": (False, "@./AGENTS.md"),
    ".github/copilot-instructions.md": (False, None),
}
# Instruction files other tools read. One of these appearing means a tool file to add above.
OTHER_TOOL_FILES = [
    ".cursorrules", ".cursor/rules", ".windsurfrules", ".windsurf/rules", ".clinerules",
    ".github/instructions", ".gemini/GEMINI.md", ".junie/guidelines.md", "CONVENTIONS.md",
]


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


def check_tool_file(rel, required, first_line, agents_norm):
    path = ROOT / rel
    if not path.is_file():
        return [f"{rel} is missing"] if required else []
    errors = []
    text = path.read_text(encoding="utf-8")
    if first_line is not None:
        first = next((l.strip() for l in text.splitlines() if l.strip()), "")
        if first != first_line:
            errors.append(f"{rel} must start with the line '{first_line}' (found: {first!r})")
    elif "AGENTS.md" not in text:
        errors.append(f"{rel} must point to AGENTS.md")
    n_lines = len(text.splitlines())
    if n_lines > MAX_TOOL_FILE_LINES:
        errors.append(f"{rel} has {n_lines} lines (limit {MAX_TOOL_FILE_LINES}); "
                      "rules for every agent belong in AGENTS.md")
    for s in sentences(text):
        norm = normalise(s)
        if len(norm) >= MIN_SENTENCE_CHARS and norm in agents_norm:
            errors.append(f"{rel} repeats AGENTS.md: {s.strip()[:100]!r}")
    return errors


def main():
    agents_path = ROOT / "AGENTS.md"
    if not agents_path.is_file():
        return report(["AGENTS.md is missing"])
    agents_norm = normalise(agents_path.read_text(encoding="utf-8"))

    errors = []
    for rel, (required, first_line) in TOOL_FILES.items():
        errors += check_tool_file(rel, required, first_line, agents_norm)

    for rel in OTHER_TOOL_FILES:
        if (ROOT / rel).exists():
            errors.append(f"{rel} is another tool's instruction file: make it point to "
                          "AGENTS.md and add it to TOOL_FILES in scripts/check_agents_md.py")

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
    print("ok    every tool file points to AGENTS.md and repeats none of it; "
          ".claude/skills/ is empty")
    return 0


if __name__ == "__main__":
    sys.exit(main())
