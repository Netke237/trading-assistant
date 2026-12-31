"""Check open PRs and long-lived integration branches for drift or merge conflicts.

Inspects every open PR whose base is `main` or an `integration/*` branch (via `gh`),
or a single `--base` / `--head` pair for local pre-flight checks before cutting a slice.

Flags a branch when:
  - `git merge-tree --write-tree --name-only` reports conflicts, OR
  - commits behind the base exceed `--max-commits` (default 25), OR
  - merge-base age behind the base tip exceeds `--max-hours` (default 24).

Age is measured between the merge-base commit timestamp and the base tip commit
timestamp (0h when 0 commits behind), so an idle branch that is already up to date
with `main` is never falsely flagged.

Warning-only by default (exit 0) so CI surfaces drift early without blocking merges.
Pass `--strict` to exit 1 when any checked branch is flagged (for example before
cutting a new slice from an integration branch).

Standard library only (Python 3.11+).
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

DEFAULT_MAX_COMMITS = 25
DEFAULT_MAX_HOURS = 24.0


@dataclass(frozen=True)
class BranchTarget:
    label: str
    base_ref: str
    head_ref: str
    url: str = ""
    base_branch: str = "main"


@dataclass(frozen=True)
class DriftResult:
    target: BranchTarget
    merge_base: str | None
    behind: int | None
    ahead: int | None
    age_hours: float | None
    conflicts: tuple[str, ...]
    error: str | None = None

    def reasons(self, *, max_commits: int, max_hours: float) -> list[str]:
        out: list[str] = []
        if self.error:
            out.append(f"error: {self.error}")
            return out
        if self.conflicts:
            names = ", ".join(self.conflicts[:5])
            extra = f" (+{len(self.conflicts) - 5} more)" if len(self.conflicts) > 5 else ""
            out.append(f"{len(self.conflicts)} conflict(s): {names}{extra}")
        if self.behind is not None and self.behind > max_commits:
            out.append(f"{self.behind} commits behind {self.target.base_ref} (> {max_commits})")
        if self.age_hours is not None and self.age_hours > max_hours:
            out.append(f"{self.age_hours:.1f}h behind {self.target.base_ref} (> {max_hours:.0f}h)")
        return out

    def is_flagged(self, *, max_commits: int, max_hours: float) -> bool:
        return bool(self.reasons(max_commits=max_commits, max_hours=max_hours))


def _git(args: list[str], *, cwd: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=cwd,
        text=True,
        encoding="utf-8",
        errors="replace",
        capture_output=True,
        check=False,
    )


def _commit_timestamp(ref: str, *, cwd: Path) -> int | None:
    proc = _git(["show", "-s", "--format=%ct", ref], cwd=cwd)
    if proc.returncode != 0:
        return None
    try:
        return int(proc.stdout.strip())
    except ValueError:
        return None


def _parse_merge_tree_conflicts(stdout: str) -> tuple[str, ...]:
    """Extract conflicted filenames from `git merge-tree --write-tree --name-only`."""
    lines = [line.strip() for line in stdout.splitlines()]
    # Line 0 is the tree OID; conflicted filenames follow until the first blank line.
    if len(lines) < 2:
        return ()
    files: list[str] = []
    for line in lines[1:]:
        if not line:
            break
        files.append(line)
    return tuple(files)


def inspect_drift(target: BranchTarget, *, cwd: Path) -> DriftResult:
    mb_proc = _git(["merge-base", target.base_ref, target.head_ref], cwd=cwd)
    if mb_proc.returncode != 0 or not mb_proc.stdout.strip():
        err = (mb_proc.stderr or mb_proc.stdout).strip() or "merge-base failed"
        return DriftResult(target, None, None, None, None, (), error=err)
    merge_base = mb_proc.stdout.strip()

    counts_proc = _git(
        ["rev-list", "--left-right", "--count", f"{target.base_ref}...{target.head_ref}"],
        cwd=cwd,
    )
    if counts_proc.returncode != 0:
        err = (counts_proc.stderr or counts_proc.stdout).strip() or "rev-list failed"
        return DriftResult(target, merge_base, None, None, None, (), error=err)
    parts = counts_proc.stdout.strip().split()
    if len(parts) != 2:
        return DriftResult(target, merge_base, None, None, None, (), error=f"unexpected rev-list output: {counts_proc.stdout!r}")
    behind, ahead = int(parts[0]), int(parts[1])

    if behind == 0:
        age_hours: float | None = 0.0
    else:
        mb_ts = _commit_timestamp(merge_base, cwd=cwd)
        base_ts = _commit_timestamp(target.base_ref, cwd=cwd)
        if mb_ts is None or base_ts is None:
            age_hours = None
        else:
            age_hours = max(0.0, (base_ts - mb_ts) / 3600.0)

    mt_proc = _git(["merge-tree", "--write-tree", "--name-only", target.base_ref, target.head_ref], cwd=cwd)
    if mt_proc.returncode == 0:
        conflicts: tuple[str, ...] = ()
    elif mt_proc.returncode == 1:
        conflicts = _parse_merge_tree_conflicts(mt_proc.stdout)
        if not conflicts:
            return DriftResult(
                target, merge_base, behind, ahead, age_hours, (),
                error="merge-tree reported conflicts without filenames",
            )
    else:
        err = (mt_proc.stderr or mt_proc.stdout).strip() or f"merge-tree exit {mt_proc.returncode}"
        return DriftResult(target, merge_base, behind, ahead, age_hours, (), error=err)

    return DriftResult(target, merge_base, behind, ahead, age_hours, conflicts)


def is_tracked_base(base_branch: str) -> bool:
    return base_branch == "main" or base_branch.startswith("integration/")


def load_open_pr_targets(
    *,
    cwd: Path,
    base_remote: str = "origin",
    pr_number: int | None = None,
) -> list[BranchTarget]:
    if pr_number is not None:
        cmd = [
            "gh", "pr", "view", str(pr_number),
            "--json", "number,title,baseRefName,headRefName,isDraft,url",
        ]
    else:
        cmd = [
            "gh", "pr", "list", "--state", "open", "--limit", "100",
            "--json", "number,title,baseRefName,headRefName,isDraft,url",
        ]
    proc = subprocess.run(cmd, cwd=cwd, text=True, encoding="utf-8", capture_output=True, check=False)
    if proc.returncode != 0:
        raise RuntimeError((proc.stderr or proc.stdout).strip() or "gh command failed")
    raw = json.loads(proc.stdout)
    items = [raw] if isinstance(raw, dict) else raw
    targets: list[BranchTarget] = []
    for pr in items:
        base_branch = pr.get("baseRefName", "")
        if not is_tracked_base(base_branch):
            continue
        draft = " (draft)" if pr.get("isDraft") else ""
        head_branch = pr["headRefName"]
        targets.append(
            BranchTarget(
                label=f"PR #{pr['number']}{draft}: {head_branch} -> {base_branch}",
                base_ref=f"{base_remote}/{base_branch}",
                head_ref=f"{base_remote}/{head_branch}",
                url=pr.get("url", ""),
                base_branch=base_branch,
            )
        )
    return targets


def format_markdown(results: list[DriftResult], *, max_commits: int, max_hours: float) -> str:
    lines = [
        "### Branch drift check",
        "",
        f"Thresholds: `> {max_commits}` commits behind, `> {max_hours:.0f}h` behind, or merge conflicts.",
        "",
        "| Target | Behind / Ahead | Age | Conflicts | Status |",
        "|---|---:|---:|---:|---|",
    ]
    if not results:
        lines.append("| _(no matching open PRs)_ | - | - | - | OK |")
        return "\n".join(lines) + "\n"
    for res in results:
        name = f"[{res.target.label}]({res.target.url})" if res.target.url else res.target.label
        ba = f"{res.behind} / {res.ahead}" if res.behind is not None else "?"
        age = f"{res.age_hours:.1f}h" if res.age_hours is not None else "?"
        conflict_count = "?" if res.error else str(len(res.conflicts))
        reasons = res.reasons(max_commits=max_commits, max_hours=max_hours)
        status = f"WARNING: {'; '.join(reasons)}" if reasons else "OK"
        lines.append(f"| {name} | {ba} | {age} | {conflict_count} | {status} |")
    return "\n".join(lines) + "\n"


def _emit_annotations(results: list[DriftResult], *, max_commits: int, max_hours: float) -> None:
    if os.environ.get("GITHUB_ACTIONS") != "true":
        return
    for res in results:
        reasons = res.reasons(max_commits=max_commits, max_hours=max_hours)
        if reasons:
            msg = f"{res.target.label}: {'; '.join(reasons)}"
            print(f"::warning title=Branch drift::{msg}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", help="Single local/remote base ref (use with --head).")
    parser.add_argument("--head", help="Single local/remote head ref (use with --base).")
    parser.add_argument("--pr", type=int, help="Check a single open PR number via gh.")
    parser.add_argument("--max-commits", type=int, default=DEFAULT_MAX_COMMITS)
    parser.add_argument("--max-hours", type=float, default=DEFAULT_MAX_HOURS)
    parser.add_argument("--strict", action="store_true", help="Exit 1 if any checked target is flagged.")
    args = parser.parse_args(argv)

    cwd = Path.cwd()
    if bool(args.base) != bool(args.head):
        parser.error("--base and --head must be passed together")

    try:
        if args.base and args.head:
            targets = [BranchTarget(label=f"{args.head} -> {args.base}", base_ref=args.base, head_ref=args.head)]
        else:
            targets = load_open_pr_targets(cwd=cwd, pr_number=args.pr)
    except Exception as exc:
        print(f"ERROR: failed to list PR targets: {exc}", file=sys.stderr)
        return 1 if args.strict else 0

    results = [inspect_drift(t, cwd=cwd) for t in targets]
    report = format_markdown(results, max_commits=args.max_commits, max_hours=args.max_hours)
    print(report, end="")
    _emit_annotations(results, max_commits=args.max_commits, max_hours=args.max_hours)

    summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_path:
        with open(summary_path, "a", encoding="utf-8") as fh:
            fh.write(report)

    any_flagged = any(r.is_flagged(max_commits=args.max_commits, max_hours=args.max_hours) for r in results)
    return 1 if (args.strict and any_flagged) else 0


if __name__ == "__main__":
    raise SystemExit(main())
