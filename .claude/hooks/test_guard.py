"""Checks for .claude/hooks/guard.py. Run: python .claude/hooks/test_guard.py

Each case feeds the hook the JSON Claude Code sends and checks the exit code:
2 = blocked, 0 = allowed. Branch-dependent cases run in throwaway repos:
MAIN is a repo with main checked out, FEAT one with a feature branch.
"""

import json
import os
import subprocess
import sys
import tempfile

HOOK = os.path.join(os.path.dirname(os.path.abspath(__file__)), "guard.py")


def run(tool, command_or_input, cwd):
    tool_input = command_or_input if isinstance(command_or_input, dict) else {"command": command_or_input}
    event = {"tool_name": tool, "tool_input": tool_input, "cwd": cwd}
    p = subprocess.run([sys.executable, HOOK], input=json.dumps(event),
                       capture_output=True, text=True)
    return p.returncode


HEREDOC_COMMIT = "git commit -m \"$(cat <<'EOF'\nchore: block reading .env files\n\nCo-Authored-By: x\nEOF\n)\""
HEREDOC_PR = ("gh pr create --title \"Guard\" --body \"$(cat <<'EOF'\n"
              "[claude] Adds a guard that blocks reading .env files (local only).\nEOF\n)\"")
HEREDOC_FILE = "git commit -F - <<'EOF'\nfix: load .env (local only)\nEOF"


def HD(msg):
    """A commit in the heredoc form Claude Code uses."""
    return "git commit -m \"$(cat <<'EOF'\n" + msg + "\nEOF\n)\""


PS_COMMIT = "git commit -m @'\nchore: stop reading .env; tidy\n'@"

# (tool, command, cwd key) -> expected exit code. cwd key: TMP, MAIN or FEAT.
CASES = [
    # force-push
    ("Bash", "git push --force", "FEAT", 2),
    ("Bash", "git push -f origin feature", "FEAT", 2),
    ("Bash", "git push origin feature --force-with-lease", "FEAT", 2),
    ("Bash", "git push --force-if-includes origin feature", "FEAT", 2),
    ("Bash", "git push -uf origin feature", "FEAT", 2),
    ("Bash", "git push origin +feature", "FEAT", 2),
    ("Bash", "git push origin +HEAD:feature", "FEAT", 2),
    ("Bash", "git push --mirror", "FEAT", 2),
    ("Bash", "echo ok; git push -f", "FEAT", 2),
    # push to main
    ("Bash", "git push origin main", "FEAT", 2),
    ("Bash", "git push origin HEAD:main", "FEAT", 2),
    ("Bash", "git push origin feature:main", "FEAT", 2),
    ("Bash", "git push origin :main", "FEAT", 2),
    ("Bash", "git push origin HEAD:refs/heads/main", "FEAT", 2),
    ("Bash", "git push --all origin", "FEAT", 2),
    ("Bash", "git -c x=y push origin main", "FEAT", 2),
    ("Bash", "bash -c 'git push origin main'", "FEAT", 2),
    ("Bash", "FOO=1 git push origin main", "FEAT", 2),
    ("Bash", "git push", "MAIN", 2),
    ("Bash", "git push -u origin HEAD", "MAIN", 2),
    ("Bash", "git push origin HEAD", "MAIN", 2),
    ("Bash", "cd {MAIN} && git push origin HEAD", "FEAT", 2),
    ("Bash", "git -C {MAIN} push", "FEAT", 2),
    ("Bash", "cd $SOMEWHERE && git push", "FEAT", 2),
    # gh admin merge
    ("Bash", "gh pr merge 12 --admin", "TMP", 2),
    ("Bash", "gh pr merge --admin 12 --merge", "TMP", 2),
    # recursive + force delete
    ("Bash", "rm -rf build", "TMP", 2),
    ("Bash", "rm -fr build", "TMP", 2),
    ("Bash", "rm -r -f build", "TMP", 2),
    ("Bash", "rm --recursive --force build", "TMP", 2),
    ("Bash", "sudo rm -Rf /tmp/x", "TMP", 2),
    ("Bash", "find . -name x | xargs rm -rf", "TMP", 2),
    ("Bash", "find . -name x -print0 | xargs -0 -I {} rm -rf {}", "TMP", 2),
    ("Bash", "find . -name __pycache__ -exec rm -rf {} +", "TMP", 2),
    ("Bash", "find . -type d -name node_modules -prune -exec rm -rf '{}' \\;", "TMP", 2),
    # .env
    ("Bash", "cat .env", "TMP", 2),
    ("Bash", "cat < .env", "TMP", 2),
    ("Bash", "git add .env", "TMP", 2),
    ("Bash", "cat backend/.env", "TMP", 2),
    ("Bash", "grep TOKEN .env.local", "TMP", 2),
    ("Bash", "source .env", "TMP", 2),
    ("Bash", "cat frontend/.env.production", "TMP", 2),
    ("Bash", "cat .env*", "TMP", 2),
    ("Bash", "cat \"C:\\GitHub\\trading-assistant\\.env\"", "TMP", 2),
    ("Bash", "python -c \"open('.env').read()\"", "TMP", 2),
    ("Bash", "python - <<'EOF'\nprint(open('.env').read())\nEOF", "TMP", 2),
    ("Bash", "gh pr create --title t --body-file .env", "TMP", 2),
    # PowerShell tool
    ("PowerShell", "git push --force", "FEAT", 2),
    ("PowerShell", "git push origin HEAD:main", "FEAT", 2),
    ("PowerShell", "git fetch origin; git push origin main", "FEAT", 2),
    ("PowerShell", "gh pr merge 5 --admin", "TMP", 2),
    ("PowerShell", "Get-Content .env", "TMP", 2),
    ("PowerShell", "Get-Content C:\\GitHub\\trading-assistant\\.env", "TMP", 2),
    ("PowerShell", "Remove-Item build -Recurse -Force", "TMP", 2),
    ("PowerShell", "rm -r -fo build", "TMP", 2),
    ("PowerShell", "Set-Location {MAIN}; git push", "FEAT", 2),
    ("PowerShell", "& git push -f", "FEAT", 2),
    # round-2 audit: commands inside message values still run checks
    ("Bash", "gh issue comment 12 --body \"$(cat .env)\"", "TMP", 2),
    ("Bash", "gh issue comment 12 --body \"Current config: $(cat backend/.env)\"", "TMP", 2),
    ("Bash", "git commit -m \"$(cat .env)\"", "FEAT", 2),
    ("Bash", "X=$(cat .env)", "TMP", 2),
    ("PowerShell", "gh issue comment 12 --body \"$(Get-Content .env -Raw)\"", "TMP", 2),
    ("PowerShell", "$x = Get-Content .env", "TMP", 2),
    ("Bash", "git checkout -b main origin/main && git push -u origin HEAD", "FEAT", 2),
    ("Bash", "git switch main && git push", "FEAT", 2),
    ("Bash", "git checkout -b \"$B\" origin/main && git push -u origin HEAD", "MAIN", 2),
    # allowed: board flow and ordinary work
    # round-2 audit: message prose with quotes, parentheses, apostrophes
    ("Bash", HD("fix(guard): add the \"Read(**/.env)\" deny rule\n\nCo-Authored-By: Claude"), "FEAT", 0),
    ("Bash", HD("fix: don't read \"cat .env\" output"), "FEAT", 0),
    ("Bash", HD("fix: \"don't\" touch .env"), "FEAT", 0),
    ("Bash", HD("fix: 27\" monitor layout\n\nDoes not touch .env loading."), "FEAT", 0),
    ("Bash", "gh pr create --title \"Guard\" --body \"$(cat <<'EOF'\n```json\n\"deny\": [\"Read(**/.env)\"]\n```\nEOF\n)\"", "TMP", 0),
    ("PowerShell", "$body = @'\nblocks reading .env files (local)\n'@\ngh pr create --title \"Guard\" --body $body", "TMP", 0),
    # round-2 audit: branch created in the same command
    ("Bash", "git checkout -b board/x-1a2b3c4d origin/main && git push -u origin HEAD", "MAIN", 0),
    ("Bash", "git switch -c board/x-1a2b3c4d origin/main && git push -u origin HEAD", "MAIN", 0),
    ("Bash", "B=\"board/x-$(python3 -c \"import secrets;print(secrets.token_hex(4))\")\" && git checkout -b \"$B\" origin/main && git push -u origin HEAD", "MAIN", 0),
    ("Bash", "git push -u origin \"$B\"", "MAIN", 0),
    # round-3 audit: computed push target; commands inside expanding messages
    ("Bash", "git push -u origin \"$(git branch --show-current)\"", "MAIN", 2),
    ("Bash", "git push -u origin $(git branch --show-current)", "MAIN", 2),
    ("Bash", "git push origin HEAD:$(git branch --show-current)", "MAIN", 2),
    ("Bash", "git push -u origin \"$(git branch --show-current)\"", "FEAT", 0),
    ("Bash", "git push -u origin board/x-$(date +%s)", "MAIN", 0),
    ("Bash", "gh issue comment 12 --body \"$(cat <<EOF\nConfig on the box:\n$(cat backend/.env)\nEOF\n)\"", "TMP", 2),
    ("Bash", "gh issue comment 12 --body-file - <<EOF\nConfig: $(cat .env)\nEOF", "TMP", 2),
    ("Bash", "gh issue comment 12 --body \"$(cat <<'EOF'\nliteral $(cat .env) text\nEOF\n)\"", "TMP", 0),
    ("Bash", "gh issue comment 12 --body \"$(cat <<EOF\nBuilt on $(date) without touching .env\nEOF\n)\"", "TMP", 0),
    ("PowerShell", "gh pr create --title x --body @\"\n$(Get-Content .env -Raw)\n\"@", "TMP", 2),
    ("PowerShell", "$body = @\"\n$(Get-Content .env -Raw)\n\"@\ngh pr create --title x --body $body", "TMP", 2),
    ("PowerShell", "$body = @\"\nBuilt on $(Get-Date) without touching .env\n\"@\ngh pr create --title x --body $body", "TMP", 0),
    ("Bash", "git push -u origin HEAD", "FEAT", 0),
    ("Bash", "git push", "FEAT", 0),
    ("Bash", "git push -u origin board/foo-1a2b3c4d", "MAIN", 0),
    ("Bash", "git push origin claude/main-menu-fix", "FEAT", 0),
    ("Bash", "git push origin feature:feature-main", "FEAT", 0),
    ("Bash", "cd {FEAT} && git push -u origin HEAD", "MAIN", 0),
    ("Bash", "git -C {FEAT} push -u origin HEAD", "MAIN", 0),
    ("Bash", "git merge origin/main", "MAIN", 0),
    ("Bash", "git fetch origin main", "MAIN", 0),
    ("Bash", "git pull origin main", "MAIN", 0),
    ("Bash", "git log origin/main..HEAD", "FEAT", 0),
    ("Bash", "gh pr merge 12 --merge --match-head-commit abc123", "TMP", 0),
    ("Bash", "gh pr view 12 --json mergeable", "TMP", 0),
    ("Bash", "python3 scripts/claim.py take PHASE-1 -m \"one line\"", "FEAT", 0),
    ("Bash", "python3 -c \"import secrets;print(secrets.token_hex(4))\"", "FEAT", 0),
    ("Bash", "rm -f build/out.txt", "TMP", 0),
    ("Bash", "rm -r emptydir", "TMP", 0),
    ("Bash", "rm file.txt", "TMP", 0),
    ("Bash", "find . -name '*.pyc' -exec rm -f {} +", "TMP", 0),
    ("Bash", "cat .env.example", "TMP", 0),
    ("Bash", "cp .env.example .env.sample", "TMP", 0),
    ("Bash", "python -m venv backend/.venv", "TMP", 0),
    ("Bash", "cat .envrc.md", "TMP", 0),
    ("Bash", "node -e \"console.log(process.env.HOME)\"", "TMP", 0),
    ("Bash", "git commit -m 'block rm -rf and force-push in docs'", "FEAT", 0),
    ("Bash", "git commit -m 'stop reading .env in the loader'", "FEAT", 0),
    ("Bash", "git commit -m \"fix: load .env (local only)\"", "FEAT", 0),
    ("Bash", "gh pr create --title 'Guard .env reads' --body 'blocks cat .env'", "TMP", 0),
    ("Bash", HEREDOC_COMMIT, "FEAT", 0),
    ("Bash", HEREDOC_PR, "TMP", 0),
    ("Bash", HEREDOC_FILE, "FEAT", 0),
    ("PowerShell", PS_COMMIT, "FEAT", 0),
    ("PowerShell", "git fetch origin; git status -sb", "FEAT", 0),
    ("PowerShell", "git push -u origin HEAD", "FEAT", 0),
    ("PowerShell", "Remove-Item build\\out.txt -Force", "TMP", 0),
    ("PowerShell", "Remove-Item x -ErrorAction SilentlyContinue -Force", "TMP", 0),
    ("PowerShell", "Get-Content .env.example", "TMP", 0),
    ("PowerShell", "echo $env:PATH", "TMP", 0),
]

READ_CASES = [
    ({"file_path": "C:/GitHub/trading-assistant/.env"}, "Read", 2),
    ({"file_path": "/repo/frontend/.env.local"}, "Read", 2),
    ({"pattern": "KEY", "path": ".env"}, "Grep", 2),
    ({"pattern": "**/.env"}, "Glob", 2),
    ({"file_path": "/repo/.env.example"}, "Read", 0),
    ({"file_path": "/repo/backend/app/config.py"}, "Read", 0),
    ({"pattern": "dotenv", "path": "backend"}, "Grep", 0),
]


def make_repo(path, branch):
    subprocess.run(["git", "init", "-q", "-b", branch, path], check=True)


def main():
    failures = []
    with tempfile.TemporaryDirectory() as tmp:
        dirs = {"TMP": tmp, "MAIN": os.path.join(tmp, "mainrepo"), "FEAT": os.path.join(tmp, "featrepo")}
        make_repo(dirs["MAIN"], "main")
        make_repo(dirs["FEAT"], "feature")
        fill = {"MAIN": dirs["MAIN"].replace("\\", "/"), "FEAT": dirs["FEAT"].replace("\\", "/")}
        for tool, cmd, where, want in CASES:
            command = cmd.replace("{MAIN}", fill["MAIN"]).replace("{FEAT}", fill["FEAT"])
            rc = run(tool, command, dirs[where])
            if rc != want:
                failures.append(f"expected {want}, got {rc}: [{tool} in {where}] {command!r}")
        for tool_input, tool, want in READ_CASES:
            rc = run(tool, tool_input, tmp)
            if rc != want:
                failures.append(f"expected {want}, got {rc}: [{tool}] {tool_input}")

    total = len(CASES) + len(READ_CASES)
    if failures:
        print("\n".join(failures))
        print(f"{len(failures)} of {total} cases failed")
        return 1
    print(f"all {total} cases pass")
    return 0


if __name__ == "__main__":
    sys.exit(main())
