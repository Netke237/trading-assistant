"""PreToolUse guard: hard blocks that no prompt can talk an agent out of.

Blocks (exit 2, reason on stderr, which Claude reads):
  - force-push in any form (--force, -f, --force-with-lease, +refspec, --mirror)
  - pushing to main (main / HEAD:main / x:main / :main / refs/heads/main,
    a bare `git push` or `git push origin HEAD` while main is checked out, --all)
  - `gh pr merge --admin`
  - `rm` with both recursive and force flags (rm -rf, -fr, -r -f, --recursive --force)
  - reading .env files (.env, .env.local, .env.production, ...; .env.example,
    .env.sample, .env.template and .env.dist stay readable)

Allowed on purpose: normal `gh pr merge` (agents still self-merge under
docs/agents/board.md step 7), `git push -u origin HEAD` on a feature branch,
`git merge origin/main`.

Approach follows Matt Pocock's git-guardrails-claude-code skill (a PreToolUse
hook that exits 2), extended to parse commands instead of matching substrings.
The permissions.deny rules in .claude/settings.json are a second layer.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import subprocess
import sys

PROTECTED = {"main", "master"}
ENV_ALLOWED_SUFFIXES = {"example", "sample", "template", "dist"}
SEPARATORS = re.compile(r"&&|\|\||[;|\n&()`]|\$\(")
ENV_IN_TEXT = re.compile(r"(?:^|[\s/'\"=<>:(,])(\.env(?:\.[A-Za-z0-9_.-]+)?)(?=$|[\s'\";|&)<>,])")
WRAPPERS = {"sudo", "command", "env", "nohup", "time", "exec", "xargs", "nice"}
GIT_OPTS_WITH_VALUE = {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--exec-path"}
PUSH_OPTS_WITH_VALUE = {"-o", "--push-option", "--repo", "--receive-pack", "--exec"}
MESSAGE_FLAGS = {"-m", "--message", "--title", "--body", "-t", "-b"}


class Blocked(Exception):
    pass


def env_name_blocked(name: str) -> bool:
    base = name.replace("\\", "/").rstrip("/").split("/")[-1]
    if base == ".env":
        return True
    if base.startswith(".env."):
        return base.split(".")[-1].lower() not in ENV_ALLOWED_SUFFIXES
    return False


def tokens_of(segment: str) -> list[str]:
    try:
        return shlex.split(segment, posix=True)
    except ValueError:
        return segment.split()


def strip_prefix(tokens: list[str]) -> list[str]:
    """Drop VAR=value assignments and wrappers such as sudo/env/xargs."""
    i = 0
    while i < len(tokens):
        t = tokens[i]
        if re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", t):
            i += 1
        elif os.path.basename(t) in WRAPPERS:
            i += 1
            while i < len(tokens) and tokens[i].startswith("-"):
                i += 1
        else:
            break
    return tokens[i:]


def prog(token: str) -> str:
    name = os.path.basename(token.replace("\\", "/")).lower()
    return name[:-4] if name.endswith(".exe") else name


def current_branch(cwd: str) -> str | None:
    try:
        out = subprocess.run(
            ["git", "-C", cwd, "symbolic-ref", "--quiet", "--short", "HEAD"],
            capture_output=True, text=True, timeout=5,
        )
        return out.stdout.strip() if out.returncode == 0 else None
    except Exception:
        return None


def check_git(args: list[str], cwd: str) -> None:
    i = 0
    while i < len(args) and args[i].startswith("-"):
        opt = args[i].split("=", 1)[0]
        if opt == "-C" and i + 1 < len(args):
            cwd = os.path.join(cwd, args[i + 1])
        i += 2 if (opt in GIT_OPTS_WITH_VALUE and "=" not in args[i]) else 1
    if i >= len(args) or args[i] != "push":
        return
    rest = args[i + 1:]
    positional: list[str] = []
    j = 0
    while j < len(rest):
        a = rest[j]
        if a.startswith("--"):
            opt = a.split("=", 1)[0]
            if opt.startswith("--force") or opt == "--mirror":
                raise Blocked("force-push is blocked (" + a + ")")
            if opt == "--all" or opt == "--branches":
                raise Blocked("`git push " + a + "` would push main too; push your branch by name")
            if opt in PUSH_OPTS_WITH_VALUE and "=" not in a:
                j += 1
        elif a.startswith("-") and len(a) > 1:
            if "f" in a[1:]:
                raise Blocked("force-push is blocked (" + a + ")")
            if a in PUSH_OPTS_WITH_VALUE:
                j += 1
        else:
            positional.append(a)
        j += 1
    refspecs = positional[1:]
    if not refspecs:
        if current_branch(cwd) in PROTECTED:
            raise Blocked("`git push` while main is checked out would push to main")
        return
    for ref in refspecs:
        if ref.startswith("+"):
            raise Blocked("force-push is blocked (+refspec " + ref + ")")
        dst = ref.rsplit(":", 1)[-1] if ":" in ref else ref
        dst = re.sub(r"^refs/heads/", "", dst)
        if dst in PROTECTED:
            raise Blocked("pushing to main is blocked (" + ref + "); open a PR instead")
        if dst == "HEAD" and current_branch(cwd) in PROTECTED:
            raise Blocked("`git push ... HEAD` while main is checked out would push to main")


def check_rm(args: list[str]) -> None:
    recursive = force = False
    for a in args:
        if a == "--":
            break
        if a in ("--recursive",):
            recursive = True
        elif a == "--force":
            force = True
        elif a.startswith("-") and not a.startswith("--"):
            recursive |= "r" in a or "R" in a
            force |= "f" in a
    if recursive and force:
        raise Blocked("`rm` with recursive + force (rm -rf) is blocked; delete specific files instead")


def check_env_tokens(tokens: list[str]) -> None:
    """Block any argument naming a .env file. The text after a message flag
    (commit message, PR title/body) is prose, not a file, so it is skipped."""
    skip_next = False
    for t in tokens:
        if skip_next:
            skip_next = False
            continue
        if t.split("=", 1)[0] in MESSAGE_FLAGS:
            skip_next = "=" not in t
            continue
        for m in ENV_IN_TEXT.finditer(t):
            if env_name_blocked(m.group(1)):
                raise Blocked("reading or touching .env files is blocked (" + m.group(1) + ")")


def check_command(cmd: str, cwd: str, depth: int = 0) -> None:
    for segment in SEPARATORS.split(cmd):
        tokens = strip_prefix(tokens_of(segment.strip()))
        if not tokens:
            continue
        check_env_tokens(tokens)
        p = prog(tokens[0])
        args = tokens[1:]
        if p in ("bash", "sh", "zsh", "dash") and "-c" in args and depth < 3:
            idx = args.index("-c")
            if idx + 1 < len(args):
                check_command(args[idx + 1], cwd, depth + 1)
        elif p == "eval" and depth < 3:
            check_command(" ".join(args), cwd, depth + 1)
        elif p == "git":
            check_git(args, cwd)
        elif p == "gh":
            if args[:2] == ["pr", "merge"] and any(a.split("=", 1)[0] == "--admin" for a in args[2:]):
                raise Blocked("`gh pr merge --admin` is blocked; a normal `gh pr merge` is still allowed")
        elif p == "rm":
            check_rm(args)


def check(event: dict) -> None:
    tool = event.get("tool_name", "")
    inp = event.get("tool_input") or {}
    cwd = event.get("cwd") or os.getcwd()
    if tool == "Bash":
        check_command(str(inp.get("command", "")), cwd)
    elif tool in ("Read", "Grep", "Glob", "NotebookRead"):
        for key in ("file_path", "path", "notebook_path"):
            val = inp.get(key)
            if isinstance(val, str) and env_name_blocked(val):
                raise Blocked("reading .env files is blocked (" + val + ")")
        pattern = inp.get("pattern") if tool == "Glob" else None
        if isinstance(pattern, str) and env_name_blocked(pattern):
            raise Blocked("reading .env files is blocked (" + pattern + ")")


def main() -> int:
    raw = sys.stdin.read()
    try:
        event = json.loads(raw) if raw.strip() else {}
    except json.JSONDecodeError:
        print("guard.py: could not parse hook input; not checked", file=sys.stderr)
        return 1
    try:
        check(event)
    except Blocked as exc:
        print("BLOCKED by .claude/hooks/guard.py: " + str(exc)
              + ". This is a hard limit; ask Kenneth in chat if it is really needed.", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
