"""Checks for .claude/hooks/guard.py. Run: python .claude/hooks/test_guard.py

Each case feeds the hook the JSON Claude Code sends and checks the exit code:
2 = blocked, 0 = allowed. Branch-dependent cases run in a throwaway repo.
"""

import json
import os
import subprocess
import sys
import tempfile

HOOK = os.path.join(os.path.dirname(os.path.abspath(__file__)), "guard.py")


def run(tool, tool_input, cwd):
    event = {"tool_name": tool, "tool_input": tool_input, "cwd": cwd}
    p = subprocess.run([sys.executable, HOOK], input=json.dumps(event),
                       capture_output=True, text=True)
    return p.returncode


def bash(cmd):
    return ("Bash", {"command": cmd})


BLOCK = [
    bash("git push --force"),
    bash("git push -f origin feature"),
    bash("git push origin feature --force-with-lease"),
    bash("git push --force-if-includes origin feature"),
    bash("git push -uf origin feature"),
    bash("git push origin +feature"),
    bash("git push origin +HEAD:feature"),
    bash("git push --mirror"),
    bash("git push origin main"),
    bash("git push origin HEAD:main"),
    bash("git push origin feature:main"),
    bash("git push origin :main"),
    bash("git push origin HEAD:refs/heads/main"),
    bash("git push --all origin"),
    bash("git -C ../other push origin main"),
    bash("cd x && git push origin main"),
    bash("echo ok; git push -f"),
    bash("bash -c 'git push origin main'"),
    bash("FOO=1 git push origin main"),
    bash("gh pr merge 12 --admin"),
    bash("gh pr merge --admin 12 --merge"),
    bash("rm -rf build"),
    bash("rm -fr build"),
    bash("rm -r -f build"),
    bash("rm --recursive --force build"),
    bash("sudo rm -Rf /tmp/x"),
    bash("find . -name x | xargs rm -rf"),
    bash("cat .env"),
    bash("cat < .env"),
    bash("git add .env"),
    bash("cat backend/.env"),
    bash("grep TOKEN .env.local"),
    bash("source .env"),
    bash("cat frontend/.env.production"),
    bash("python -c \"open('.env').read()\""),
    ("Read", {"file_path": "C:/GitHub/trading-assistant/.env"}),
    ("Read", {"file_path": "/repo/frontend/.env.local"}),
    ("Grep", {"pattern": "KEY", "path": ".env"}),
    ("Glob", {"pattern": "**/.env"}),
]

ALLOW = [
    bash("git push -u origin HEAD"),
    bash("git push -u origin board/foo-1a2b3c4d"),
    bash("git push origin claude/main-menu-fix"),
    bash("git push origin feature:feature-main"),
    bash("git merge origin/main"),
    bash("git fetch origin main"),
    bash("git pull origin main"),
    bash("git log origin/main..HEAD"),
    bash("gh pr merge 12 --merge --match-head-commit abc123"),
    bash("gh pr view 12 --json mergeable"),
    bash("rm -f build/out.txt"),
    bash("rm -r emptydir"),
    bash("rm file.txt"),
    bash("cat .env.example"),
    bash("cp .env.example .env.sample"),
    bash("python -m venv backend/.venv"),
    bash("node -e \"console.log(process.env.HOME)\""),
    bash("echo $env:PATH"),
    bash("git commit -m 'block rm -rf and force-push in docs'"),
    bash("git commit -m 'stop reading .env in the loader'"),
    bash("gh pr create --title 'Guard .env reads' --body 'blocks cat .env'"),
    ("Read", {"file_path": "/repo/.env.example"}),
    ("Read", {"file_path": "/repo/backend/app/config.py"}),
    ("Grep", {"pattern": "dotenv", "path": "backend"}),
]


def main():
    failures = []
    with tempfile.TemporaryDirectory() as tmp:
        for case_list, want in ((BLOCK, 2), (ALLOW, 0)):
            for tool, inp in case_list:
                rc = run(tool, inp, tmp)
                if rc != want:
                    failures.append(f"{'BLOCK' if want == 2 else 'ALLOW'} expected, got {rc}: {tool} {inp}")

        # Branch-dependent: a bare push, or HEAD, while main is checked out.
        repo = os.path.join(tmp, "repo")
        subprocess.run(["git", "init", "-q", "-b", "main", repo], check=True)
        for cmd, want in (("git push", 2), ("git push -u origin HEAD", 2), ("git push origin HEAD", 2)):
            rc = run("Bash", {"command": cmd}, repo)
            if rc != want:
                failures.append(f"on main: {cmd!r} expected {want}, got {rc}")
        subprocess.run(["git", "-C", repo, "checkout", "-q", "-b", "feature"], check=True)
        for cmd, want in (("git push", 0), ("git push -u origin HEAD", 0)):
            rc = run("Bash", {"command": cmd}, repo)
            if rc != want:
                failures.append(f"on feature: {cmd!r} expected {want}, got {rc}")

    total = len(BLOCK) + len(ALLOW) + 5
    if failures:
        print("\n".join(failures))
        print(f"{len(failures)} of {total} cases failed")
        return 1
    print(f"all {total} cases pass")
    return 0


if __name__ == "__main__":
    sys.exit(main())
