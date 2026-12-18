"""PreToolUse guard: hard blocks that no prompt can talk an agent out of.

Runs for the Bash and PowerShell tools. Blocks (exit 2, reason on stderr,
which Claude reads):
  - force-push in any form (--force, -f, --force-with-lease, +refspec, --mirror)
  - pushing to main (main / HEAD:main / x:main / :main / refs/heads/main,
    --all, or a bare `git push` / `git push origin HEAD` while main is checked
    out where the push runs, following `cd` and `git checkout -b/switch -c`
    earlier in the same command)
  - `gh pr merge --admin`
  - recursive + force delete: rm -rf / -fr / -r -f / --recursive --force,
    also inside `find -exec` and `xargs`, and PowerShell
    `Remove-Item -Recurse -Force` (and its aliases rm, ri, del, rd, rmdir, erase)
  - any command naming a .env file (.env, .env.local, .env*, backslash paths;
    .env.example, .env.sample, .env.template and .env.dist stay allowed).
    Commit messages and PR/issue titles and bodies (-m, --message, --title,
    --body, heredocs inside them, heredocs fed to git or gh, PowerShell
    here-strings) are prose and are not checked; commands run inside them,
    such as `--body "$(cat .env)"`, still are.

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
HEREDOC = re.compile(r"<<-?\s*(['\"]?)([A-Za-z0-9_]+)\1")
PLACEHOLDER = re.compile(r"@@(SUB|HS|HX)\d+@@")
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
NEW_BRANCH_FLAGS = {"-b", "-B", "-c", "-C", "--orphan", "--create", "--force-create"}
UNKNOWN = object()  # a directory or branch the guard could not resolve


class Blocked(Exception):
    pass


# ---------------------------------------------------------------- splitting

def skip_heredoc_bodies(cmd: str, j: int, delims: list):
    """From index j (start of the line after a heredoc operator), read one body
    per (delimiter, quoted) pair. Returns ([(body, quoted)], index after the
    last delimiter line)."""
    bodies, n = [], len(cmd)
    for delim, quoted in delims:
        body = []
        while j < n:
            k = cmd.find("\n", j)
            k = n if k == -1 else k
            line = cmd[j:k].rstrip("\r")
            j = k + 1
            if line.strip() == delim:
                break
            body.append(line)
        bodies.append(("\n".join(body), quoted))
    return bodies, min(j, n)


def match_substitution(cmd: str, i: int, ps: bool) -> int:
    """i is just after `$(`. Return the index of the matching `)` (or len).
    Quotes, nested `$(...)` and heredoc bodies inside are skipped as a unit,
    the way the shell reads them."""
    esc = "`" if ps else "\\"
    depth, state, pending, n = 1, None, [], len(cmd)
    while i < n:
        c = cmd[i]
        if state == "'":
            if c == "'":
                state = None
            i += 1
            continue
        if c == esc:
            i += 2
            continue
        if state == '"':
            if c == '"':
                state = None
            elif c == "$" and cmd[i + 1:i + 2] == "(":
                i = match_substitution(cmd, i + 2, ps) + 1
                continue
            i += 1
            continue
        if c in ("'", '"'):
            state = c
        elif not ps and cmd.startswith("<<", i) and not cmd.startswith("<<<", i):
            m = HEREDOC.match(cmd, i)
            if m:
                pending.append((m.group(2), bool(m.group(1))))
                i = m.end()
                continue
        elif c == "\n" and pending:
            _, i = skip_heredoc_bodies(cmd, i + 1, pending)
            pending = []
            continue
        elif c == "$" and cmd[i + 1:i + 2] == "(":
            i = match_substitution(cmd, i + 2, ps) + 1
            continue
        elif c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
            if depth == 0:
                return i
        i += 1
    return n


def split_segments(cmd: str, ps: bool):
    """Split a command line into simple commands on unquoted ; & | ( ) { }
    newline and backticks, keeping quoted text intact.

    Each `$(...)` (quoted or not) becomes an @@SUBn@@ placeholder and each
    PowerShell here-string an @@HSn@@ placeholder; their text is in the
    returned dict. Segments are (text, heredoc_bodies)."""
    segs: list[tuple[str, list[str]]] = []
    parts: dict[str, str] = {}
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

    def placeholder(kind: str, text: str) -> str:
        key = "@@%s%d@@" % (kind, len(parts))
        parts[key] = text
        return key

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
        if c == "$" and cmd[i + 1:i + 2] == "(":
            end = match_substitution(cmd, i + 2, ps)
            cur.append(placeholder("SUB", cmd[i + 2:end]))
            i = end + 1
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
            cur.append(placeholder("HS" if quote == "'" else "HX", cmd[i + 2:end]))
            i = min(n, end + 3)
            continue
        if c in ("'", '"'):
            state = c
            cur.append(c)
            i += 1
            continue
        if not ps and cmd.startswith("<<", i) and not cmd.startswith("<<<", i):
            m = HEREDOC.match(cmd, i)
            if m:
                pending.append((m.group(2), bool(m.group(1))))
                cur.append(m.group(0))
                i = m.end()
                continue
        if c == "\r":
            i += 1
            continue
        if c == "\n":
            found, i = skip_heredoc_bodies(cmd, i + 1, pending)
            bodies.extend(found)
            pending = []
            flush()
            continue
        if c in ";|&(){}" or (c == "`" and not ps):
            flush()
            i += 1
            continue
        cur.append(c)
        i += 1
    flush()
    return segs, parts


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


def check_env(text: str) -> None:
    for m in ENV_IN_TEXT.finditer(text.replace("\\", "/")):
        if env_name_blocked(m.group(1)):
            raise Blocked("reading or touching .env files is blocked (" + m.group(1) + ")")


# ---------------------------------------------------------------- directories and branches

def resolve_dir(base, target: str):
    if base is UNKNOWN or PLACEHOLDER.search(target):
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


def branch_at(cwd, override=None) -> str | None:
    """The branch a push from cwd would use. `override` is a branch an earlier
    `git checkout -b` / `git switch` in the same command switched to."""
    if override is UNKNOWN or (override is None and cwd is UNKNOWN):
        raise Blocked(
            "cannot tell which branch this push runs on; push the branch by name, "
            "e.g. `git push -u origin <branch>`, or cd to a literal path first"
        )
    if override is not None:
        return override
    try:
        out = subprocess.run(
            ["git", "-C", cwd, "symbolic-ref", "--quiet", "--short", "HEAD"],
            capture_output=True, text=True, timeout=5,
        )
        return out.stdout.strip() if out.returncode == 0 else None
    except Exception:
        return None


def branch_name(token: str, ctx: dict):
    """A branch name typed in the command. Shell variables set earlier in the
    same command are expanded. A name that is partly computed (for example
    `board/x-$(...)`) counts as not main when its fixed text already rules main
    out; a fully unknown name stays UNKNOWN."""
    name = re.sub(r"\$\{?([A-Za-z_][A-Za-z0-9_]*)\}?",
                  lambda m: ctx["vars"].get(m.group(1), m.group(0)), token)
    name = re.sub(r"^refs/heads/", "", name)
    if "$" not in name and not PLACEHOLDER.search(name):
        return name
    fixed = PLACEHOLDER.sub("", re.sub(r"\$\{?[A-Za-z_][A-Za-z0-9_]*\}?", "", name))
    if fixed and not any(fixed in p for p in PROTECTED):
        return "<computed:" + name + ">"
    return UNKNOWN


# ---------------------------------------------------------------- programs

def check_git(args: list[str], ctx: dict) -> None:
    cwd = ctx["cwd"]
    used_dash_c = False
    i = 0
    while i < len(args) and args[i].startswith("-"):
        opt = args[i].split("=", 1)[0]
        if opt == "-C" and i + 1 < len(args):
            cwd = resolve_dir(cwd, args[i + 1])
            used_dash_c = True
        i += 2 if (opt in GIT_OPTS_WITH_VALUE and "=" not in args[i]) else 1
    if i >= len(args):
        return
    sub, rest = args[i], args[i + 1:]
    override = None if used_dash_c else ctx["branch"]

    if sub in ("checkout", "switch"):
        if used_dash_c:
            return
        for k, a in enumerate(rest):
            if a.split("=", 1)[0] in NEW_BRANCH_FLAGS:
                value = a.split("=", 1)[1] if "=" in a else (rest[k + 1] if k + 1 < len(rest) else "")
                ctx["branch"] = branch_name(value, ctx) if value else UNKNOWN
                return
        if "--" in rest:
            return
        positional = [a for a in rest if not a.startswith("-")]
        if positional:
            ctx["branch"] = branch_name(positional[0], ctx)
        return

    if sub != "push":
        return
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
        if branch_at(cwd, override) in PROTECTED:
            raise Blocked("`git push` while main is checked out would push to main")
        return
    for ref in refspecs:
        if ref.startswith("+"):
            raise Blocked("force-push is blocked (+refspec " + ref + ")")
        dst = ref.rsplit(":", 1)[-1] if ":" in ref else ref
        dst = re.sub(r"^refs/heads/", "", dst)
        if dst in PROTECTED:
            raise Blocked("pushing to main is blocked (" + ref + "); open a PR instead")
        computed = False
        if PLACEHOLDER.search(dst):
            # e.g. "$(git branch --show-current)": with no fixed text that rules
            # main out, it may well be the current branch, so check that.
            fixed = PLACEHOLDER.sub("", dst)
            computed = not fixed or any(fixed in p for p in PROTECTED)
        if (dst == "HEAD" or computed) and branch_at(cwd, override) in PROTECTED:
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

def check_expansions(text: str, ctx: dict, ps: bool, depth: int) -> None:
    """Text that the shell expands (an unquoted-delimiter heredoc, a PowerShell
    @"..."@ here-string) is prose, but the commands inside it still run."""
    if depth >= 4:
        return
    i = text.find("$(")
    while i != -1:
        end = match_substitution(text, i + 2, ps)
        check_command(text[i + 2:end], ctx["cwd"], ps, depth + 1)
        i = text.find("$(", end)
    if not ps:
        for inner in re.findall(r"`([^`]*)`", text):
            check_command(inner, ctx["cwd"], ps, depth + 1)


def check_token_text(t: str, parts: dict, ctx: dict, ps: bool, depth: int, prose: bool) -> None:
    """Run every `$(...)` inside the token as a command; check the token's own
    text for .env unless it is message prose."""
    for m in PLACEHOLDER.finditer(t):
        if m.group(1) == "SUB" and depth < 4:
            check_command(parts[m.group(0)], ctx["cwd"], ps, depth + 1, prose_bodies=prose)
        elif m.group(1) == "HX":
            check_expansions(parts[m.group(0)], ctx, ps, depth)
    if prose:
        return
    literal = PLACEHOLDER.sub(lambda m: " " if m.group(1) == "SUB" else parts[m.group(0)], t)
    check_env(literal)


def check_tokens(raw: list[str], bodies: list[str], ctx: dict, parts: dict,
                 ps: bool, depth: int, prose_bodies: bool = False) -> None:
    if not raw:
        for body, quoted in bodies:
            if not quoted:
                check_expansions(body, ctx, ps, depth)
            if not prose_bodies:
                check_env(body)
        return

    # PowerShell `$var = <value>`: a lone here-string is prose, anything else
    # is a command.
    if ps and len(raw) >= 2 and raw[0].startswith("$") and raw[1] == "=":
        value = raw[2:]
        if len(value) == 1 and re.fullmatch(r"@@H[SX]\d+@@", value[0]):
            check_token_text(value[0], parts, ctx, ps, depth, prose=True)
            return
        check_tokens(value, bodies, ctx, parts, ps, depth, prose_bodies)
        return

    tokens = strip_prefix(raw)
    if not tokens:  # a pure `NAME=value` segment: remember it for branch names
        for t in raw:
            name, _, value = t.partition("=")
            ctx["vars"][name] = value
    p = prog(tokens[0]) if tokens else ""
    args = tokens[1:]

    is_message_value = False
    for t in raw:
        if is_message_value:
            check_token_text(t, parts, ctx, ps, depth, prose=True)
            is_message_value = False
            continue
        flag = t.split("=", 1)[0]
        if flag in MESSAGE_FLAGS:
            if "=" in t:
                check_token_text(t, parts, ctx, ps, depth, prose=True)
            else:
                is_message_value = True
            continue
        check_token_text(t, parts, ctx, ps, depth, prose=False)

    for body, quoted in bodies:
        if prose_bodies or p in PROSE_PROGRAMS:
            if not quoted:
                check_expansions(body, ctx, ps, depth)
            continue
        if p in SHELLS and depth < 4:
            check_command(body, ctx["cwd"], ps=False, depth=depth + 1)
        else:
            if not quoted:
                check_expansions(body, ctx, ps, depth)
            check_env(body)

    if p in CD_PROGRAMS:
        target = next((a for a in args if not a.startswith("-")), "~")
        ctx["cwd"] = resolve_dir(ctx["cwd"], target)
        ctx["branch"] = None
    elif p in SHELLS and depth < 4:
        for idx, a in enumerate(args):
            if a.lower() in SHELL_CMD_FLAGS and idx + 1 < len(args):
                inner = PLACEHOLDER.sub(lambda m: "$(" + parts[m.group(0)] + ")" if m.group(1) == "SUB" else parts[m.group(0)], args[idx + 1])
                check_command(inner, ctx["cwd"], ps=p in ("pwsh", "powershell"), depth=depth + 1)
                break
    elif p in EVALS and depth < 4:
        joined = PLACEHOLDER.sub(lambda m: "$(" + parts[m.group(0)] + ")" if m.group(1) == "SUB" else parts[m.group(0)], " ".join(args))
        check_command(joined, ctx["cwd"], ps, depth + 1)
    elif p == "git":
        check_git(args, ctx)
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
                    check_tokens(sub, [], ctx, parts, ps, depth + 1)
            i += 1


def check_command(cmd: str, cwd, ps: bool = False, depth: int = 0, prose_bodies: bool = False) -> None:
    segments, parts = split_segments(cmd, ps)
    ctx = {"cwd": cwd, "branch": None, "vars": {}}
    for text, bodies in segments:
        check_tokens(tokens_of(text.strip(), ps), bodies, ctx, parts, ps, depth, prose_bodies)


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
