"""PreToolUse guard: hard blocks that no prompt can talk an agent out of.

Runs for the Bash and PowerShell tools. Blocks (exit 2, reason on stderr,
which Claude reads):
  - force-push in any form (--force, -f, --force-with-lease, +refspec, --mirror)
  - pushing to main (main / HEAD:main / x:main / :main / refs/heads/main,
    --all, or a bare `git push` / `git push origin HEAD` while main is checked
    out in the directory the push runs in, following `cd`)
  - `gh pr merge --admin`
  - recursive + force delete: rm -rf / -fr / -r -f / --recursive --force,
    also inside `find -exec` and `xargs`, and PowerShell
    `Remove-Item -Recurse -Force` (and its aliases rm, ri, del, rd, rmdir, erase)
  - any command naming a .env file (.env, .env.local, .env*, backslash paths;
    .env.example, .env.sample, .env.template and .env.dist stay allowed).
    Commit messages and PR/issue titles and bodies (-m, --message, --title,
    --body, and heredocs fed to git or gh) are prose and are not checked.

Allowed on purpose: normal `gh pr merge` (agents still self-merge under
docs/agents/board.md step 7), `git push -u origin HEAD` on a feature branch,
`git merge origin/main`.

The Read/Grep/Glob tools are covered by the Read(...) rules in
.claude/settings.json, not by this hook, so file reads stay fast.

Approach follows Matt Pocock's git-guardrails-claude-code skill (a PreToolUse
hook that exits 2), extended to parse commands instead of matching substrings.
It sees the command an agent types, not commands a script runs internally.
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
ENV_IN_TEXT = re.compile(
    r"(?:^|[\s/'\"=<>:(,@])(\.env(?:[.*?\[][A-Za-z0-9_.*?\[\]-]*)?)(?=$|[\s'\";|&)<>,])"
)
WRAPPERS = {"sudo", "command", "env", "nohup", "time", "exec", "nice", "xargs"}
XARGS_OPTS_WITH_VALUE = {"-I", "-i", "-n", "-P", "-L", "-l", "-d", "-s", "-E", "-e", "-a"}
SHELLS = {"bash", "sh", "zsh", "dash", "pwsh", "powershell"}
SHELL_CMD_FLAGS = {"-c", "-command", "-c:", "/c"}
EVALS = {"eval", "invoke-expression", "iex"}
CD_PROGRAMS = {"cd", "pushd", "chdir", "set-location", "sl", "push-location"}
RM_PROGRAMS = {"rm", "remove-item", "ri", "del", "erase", "rd", "rmdir"}
FIND_EXEC = {"-exec", "-execdir", "-ok", "-okdir"}
PROSE_PROGRAMS = {"git", "gh"}
MESSAGE_FLAGS = {"-m", "--message", "--title", "--body", "-t", "-b", "--notes", "--subject"}
GIT_OPTS_WITH_VALUE = {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--exec-path"}
PUSH_OPTS_WITH_VALUE = {"-o", "--push-option", "--repo", "--receive-pack", "--exec"}
UNKNOWN = object()  # a directory the guard could not resolve (e.g. `cd $VAR`)


class Blocked(Exception):
    pass


# ---------------------------------------------------------------- splitting

def split_segments(cmd: str, ps: bool):
    """Split a command line into simple commands on unquoted ; & | ( ) { }
    newline and command substitution, keeping quoted text intact.

    Returns (segments, herestrings): segments are (text, heredoc_bodies);
    PowerShell here-strings are replaced by @@HSn@@ placeholders whose text is
    in herestrings."""
    segs: list[tuple[str, list[str]]] = []
    herestrings: dict[str, str] = {}
    cur: list[str] = []
    bodies: list[str] = []
    pending: list[str] = []
    esc = "`" if ps else "\\"
    state = None
    i, n = 0, len(cmd)

    def flush():
        nonlocal cur, bodies
        segs.append(("".join(cur), bodies))
        cur, bodies = [], []

    while i < n:
        c = cmd[i]
        if state == "'":
            cur.append(c)
            if c == "'":
                state = None
            i += 1
            continue
        if c == esc:
            nxt = cmd[i + 1] if i + 1 < n else ""
            cur.append(" " if nxt in ("\n", "\r") else c + nxt)
            i += 2
            continue
        if state == '"':
            cur.append(c)
            if c == '"':
                state = None
            i += 1
            continue
        if ps and c == "@" and cmd[i + 1:i + 2] in ("'", '"') and cmd[i + 2:i + 3] in ("\n", "\r"):
            quote = cmd[i + 1]
            end = cmd.find("\n" + quote + "@", i + 2)
            end = n if end == -1 else end
            key = "@@HS%d@@" % len(herestrings)
            herestrings[key] = cmd[i + 2:end]
            cur.append(key)
            i = min(n, end + 3)
            continue
        if c in ("'", '"'):
            state = c
            cur.append(c)
            i += 1
            continue
        if not ps and cmd.startswith("<<", i) and not cmd.startswith("<<<", i):
            m = re.match(r"<<-?\s*(['\"]?)([A-Za-z0-9_]+)\1", cmd[i:])
            if m:
                pending.append(m.group(2))
                cur.append(m.group(0))
                i += len(m.group(0))
                continue
        if c == "\r":
            i += 1
            continue
        if c == "\n":
            j = i + 1
            for delim in pending:
                body = []
                while j < n:
                    k = cmd.find("\n", j)
                    k = n if k == -1 else k
                    line = cmd[j:k].rstrip("\r")
                    j = k + 1
                    if line.strip() == delim:
                        break
                    body.append(line)
                bodies.append("\n".join(body))
            pending = []
            flush()
            i = j
            continue
        if c == "$" and cmd[i + 1:i + 2] == "(":
            flush()
            i += 2
            continue
        if c in ";|&(){}" or (c == "`" and not ps):
            flush()
            i += 1
            continue
        cur.append(c)
        i += 1
    flush()
    return segs, herestrings


def tokens_of(segment: str, ps: bool) -> list[str]:
    lexer = shlex.shlex(segment, posix=True)
    lexer.whitespace_split = True
    lexer.commenters = ""
    if ps:
        lexer.escape = "`"
    try:
        return list(lexer)
    except ValueError:
        return segment.split()


def prog(token: str) -> str:
    name = os.path.basename(token.replace("\\", "/")).lower()
    return name[:-4] if name.endswith(".exe") else name


def strip_prefix(tokens: list[str]) -> list[str]:
    """Drop VAR=value assignments and wrappers such as sudo/env/xargs."""
    i = 0
    while i < len(tokens):
        t = tokens[i]
        if re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", t):
            i += 1
        elif prog(t) in WRAPPERS:
            is_xargs = prog(t) == "xargs"
            i += 1
            while i < len(tokens) and tokens[i].startswith("-"):
                takes_value = is_xargs and tokens[i] in XARGS_OPTS_WITH_VALUE
                i += 2 if takes_value else 1
        else:
            break
    return tokens[i:]


# ---------------------------------------------------------------- .env

def env_name_blocked(name: str) -> bool:
    base = name.replace("\\", "/").rstrip("/").split("/")[-1]
    if base == ".env":
        return True
    if not base.startswith(".env"):
        return False
    rest = base[4:]
    if any(ch in rest for ch in "*?["):
        return True
    if rest.startswith("."):
        return rest.split(".")[-1].lower() not in ENV_ALLOWED_SUFFIXES
    return False


def env_hit(text: str) -> str | None:
    for m in ENV_IN_TEXT.finditer(text.replace("\\", "/")):
        if env_name_blocked(m.group(1)):
            return m.group(1)
    return None


def check_env(text: str) -> None:
    hit = env_hit(text)
    if hit:
        raise Blocked("reading or touching .env files is blocked (" + hit + ")")


# ---------------------------------------------------------------- directories

def resolve_dir(base, target: str):
    if base is UNKNOWN:
        return UNKNOWN
    t = os.path.expanduser(target)
    if "$" in t or t == "-":
        return UNKNOWN
    if os.name == "nt":
        m = re.match(r"^/([a-zA-Z])(/.*)?$", t)
        if m:
            t = m.group(1) + ":" + (m.group(2) or "/")
    if not (os.path.isabs(t) or re.match(r"^[A-Za-z]:", t)):
        t = os.path.join(base, t)
    t = os.path.normpath(t)
    return t if os.path.isdir(t) else UNKNOWN


def current_branch(cwd) -> str | None:
    if cwd is UNKNOWN:
        raise Blocked(
            "cannot tell which branch this push runs on (the directory could not be resolved); "
            "push the branch by name, e.g. `git push -u origin <branch>`, or cd to a literal path"
        )
    try:
        out = subprocess.run(
            ["git", "-C", cwd, "symbolic-ref", "--quiet", "--short", "HEAD"],
            capture_output=True, text=True, timeout=5,
        )
        return out.stdout.strip() if out.returncode == 0 else None
    except Exception:
        return None


# ---------------------------------------------------------------- programs

def check_git(args: list[str], cwd) -> None:
    i = 0
    while i < len(args) and args[i].startswith("-"):
        opt = args[i].split("=", 1)[0]
        if opt == "-C" and i + 1 < len(args):
            cwd = resolve_dir(cwd, args[i + 1])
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
            if opt in ("--all", "--branches"):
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


def check_rm(p: str, args: list[str], ps: bool) -> None:
    recursive = force = False
    unix_rm = p == "rm" and not ps
    for a in args:
        if a == "--":
            break
        low = a.lower()
        if low == "--recursive":
            recursive = True
        elif low == "--force":
            force = True
        elif low.startswith("-") and not low.startswith("--") and len(low) > 1:
            name = low[1:].split(":", 1)[0]
            if unix_rm:
                recursive |= "r" in name
                force |= "f" in name
            else:
                recursive |= "recurse".startswith(name)
                force |= len(name) >= 2 and "force".startswith(name)
    if recursive and force:
        raise Blocked("recursive + force delete (rm -rf / Remove-Item -Recurse -Force) is blocked; "
                      "delete specific files instead")


# ---------------------------------------------------------------- driver

def check_tokens(tokens: list[str], bodies: list[str], cwd_box: list, herestrings: dict,
                 ps: bool, depth: int) -> None:
    tokens = strip_prefix(tokens)
    if not tokens:
        for body in bodies:
            check_env(body)
        return
    p = prog(tokens[0])
    args = tokens[1:]

    # .env anywhere in the command, except message prose for git/gh.
    skip_next = False
    for t in tokens:
        if skip_next:
            skip_next = False
            continue
        if t.split("=", 1)[0] in MESSAGE_FLAGS:
            skip_next = "=" not in t
            continue
        for key, text in herestrings.items():
            t = t.replace(key, text)
        check_env(t)
        if depth < 3 and ("$(" in t or "`" in t and not ps):
            inner = re.search(r"\$\((.*)\)", t, re.S)
            if inner:
                check_command(inner.group(1), cwd_box[0], ps, depth + 1)
    for body in bodies:
        if p in PROSE_PROGRAMS:
            continue
        if p in SHELLS and depth < 3:
            check_command(body, cwd_box[0], ps=False, depth=depth + 1)
        else:
            check_env(body)

    if p in CD_PROGRAMS:
        target = next((a for a in args if not a.startswith("-")), "~")
        cwd_box[0] = resolve_dir(cwd_box[0], target)
    elif p in SHELLS and depth < 3:
        for idx, a in enumerate(args):
            if a.lower() in SHELL_CMD_FLAGS and idx + 1 < len(args):
                check_command(args[idx + 1], cwd_box[0], ps=p in ("pwsh", "powershell"),
                              depth=depth + 1)
                break
    elif p in EVALS and depth < 3:
        check_command(" ".join(args), cwd_box[0], ps, depth + 1)
    elif p == "git":
        check_git(args, cwd_box[0])
    elif p == "gh":
        if args[:2] == ["pr", "merge"] and any(a.split("=", 1)[0] == "--admin" for a in args[2:]):
            raise Blocked("`gh pr merge --admin` is blocked; a normal `gh pr merge` is still allowed")
    elif p in RM_PROGRAMS:
        check_rm(p, args, ps)
    elif p == "find":
        i = 0
        while i < len(args):
            if args[i] in FIND_EXEC:
                sub = []
                i += 1
                while i < len(args) and args[i] not in (";", "+"):
                    sub.append(args[i])
                    i += 1
                if sub:
                    check_tokens(sub, [], cwd_box, herestrings, ps, depth + 1)
            i += 1


def check_command(cmd: str, cwd, ps: bool = False, depth: int = 0) -> None:
    segments, herestrings = split_segments(cmd, ps)
    cwd_box = [cwd]
    for text, bodies in segments:
        check_tokens(tokens_of(text.strip(), ps), bodies, cwd_box, herestrings, ps, depth)


def check(event: dict) -> None:
    tool = event.get("tool_name", "")
    inp = event.get("tool_input") or {}
    cwd = event.get("cwd") or os.getcwd()
    if tool in ("Bash", "PowerShell"):
        check_command(str(inp.get("command", "")), cwd, ps=tool == "PowerShell")
    elif tool in ("Read", "Grep", "Glob", "NotebookRead"):
        for key in ("file_path", "path", "notebook_path", "pattern"):
            val = inp.get(key)
            if isinstance(val, str) and (key != "pattern" or tool == "Glob") and env_name_blocked(val):
                raise Blocked("reading .env files is blocked (" + val + ")")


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
