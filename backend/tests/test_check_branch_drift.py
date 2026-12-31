"""Tests for scripts/check_branch_drift.py using a real temporary git repo."""
from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "check_branch_drift.py"
SPEC = importlib.util.spec_from_file_location("check_branch_drift", SCRIPT)
assert SPEC and SPEC.loader
drift = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = drift
SPEC.loader.exec_module(drift)


def _git(repo: Path, *args: str, date: str | None = None) -> str:
    env = None
    if date is not None:
        import os
        env = {**os.environ, "GIT_AUTHOR_DATE": date, "GIT_COMMITTER_DATE": date}
    proc = subprocess.run(
        ["git", *args],
        cwd=repo,
        env=env,
        text=True,
        capture_output=True,
        check=True,
    )
    return proc.stdout.strip()


def _init_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.email", "test@example.com")
    _git(repo, "config", "user.name", "Test")
    (repo / "shared.txt").write_text("base\n", encoding="utf-8")
    _git(repo, "add", "shared.txt")
    _git(repo, "commit", "-m", "base", date="2026-12-20T00:00:00Z")
    return repo


def test_up_to_date_branch_is_clean(tmp_path: Path):
    repo = _init_repo(tmp_path)
    _git(repo, "checkout", "-b", "feat/clean")
    (repo / "feat.txt").write_text("hello\n", encoding="utf-8")
    _git(repo, "add", "feat.txt")
    _git(repo, "commit", "-m", "feat", date="2026-12-20T01:00:00Z")

    res = drift.inspect_drift(drift.BranchTarget("feat", "main", "feat/clean"), cwd=repo)
    assert res.behind == 0
    assert res.ahead == 1
    assert res.age_hours == 0.0
    assert res.conflicts == ()
    assert not res.is_flagged(max_commits=25, max_hours=24.0)


def test_commit_and_age_drift_are_flagged(tmp_path: Path):
    repo = _init_repo(tmp_path)
    _git(repo, "checkout", "-b", "integration/long")
    (repo / "branch.txt").write_text("branch\n", encoding="utf-8")
    _git(repo, "add", "branch.txt")
    _git(repo, "commit", "-m", "branch work", date="2026-12-20T01:00:00Z")

    _git(repo, "checkout", "main")
    for i in range(3):
        (repo / f"m{i}.txt").write_text(f"{i}\n", encoding="utf-8")
        _git(repo, "add", f"m{i}.txt")
        _git(repo, "commit", "-m", f"m{i}", date=f"2026-12-22T0{i}:00:00Z")

    res = drift.inspect_drift(drift.BranchTarget("integration/long", "main", "integration/long"), cwd=repo)
    assert res.behind == 3
    assert res.ahead == 1
    assert res.age_hours == pytest.approx(50.0, abs=0.1)
    assert res.conflicts == ()
    reasons = res.reasons(max_commits=2, max_hours=24.0)
    assert any("3 commits behind" in r for r in reasons)
    assert any("50.0h behind" in r for r in reasons)


def test_merge_conflicts_are_detected(tmp_path: Path):
    repo = _init_repo(tmp_path)
    _git(repo, "checkout", "-b", "feat/conflict")
    (repo / "shared.txt").write_text("from branch\n", encoding="utf-8")
    _git(repo, "add", "shared.txt")
    _git(repo, "commit", "-m", "branch edit", date="2026-12-20T01:00:00Z")

    _git(repo, "checkout", "main")
    (repo / "shared.txt").write_text("from main\n", encoding="utf-8")
    _git(repo, "add", "shared.txt")
    _git(repo, "commit", "-m", "main edit", date="2026-12-20T02:00:00Z")

    res = drift.inspect_drift(drift.BranchTarget("feat/conflict", "main", "feat/conflict"), cwd=repo)
    assert res.conflicts == ("shared.txt",)
    assert res.is_flagged(max_commits=25, max_hours=24.0)
    report = drift.format_markdown([res], max_commits=25, max_hours=24.0)
    assert "WARNING:" in report
    assert "shared.txt" in report


def test_is_tracked_base_matches_main_and_integration_only():
    assert drift.is_tracked_base("main")
    assert drift.is_tracked_base("integration/trend-validation-875")
    assert not drift.is_tracked_base("board/some-slice")
    assert not drift.is_tracked_base("develop")


def test_strict_flag_controls_exit_code(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    repo = _init_repo(tmp_path)
    _git(repo, "checkout", "-b", "feat/conflict")
    (repo / "shared.txt").write_text("branch\n", encoding="utf-8")
    _git(repo, "add", "shared.txt")
    _git(repo, "commit", "-m", "branch", date="2026-12-20T01:00:00Z")
    _git(repo, "checkout", "main")
    (repo / "shared.txt").write_text("main\n", encoding="utf-8")
    _git(repo, "add", "shared.txt")
    _git(repo, "commit", "-m", "main", date="2026-12-20T02:00:00Z")

    monkeypatch.chdir(repo)
    assert drift.main(["--base", "main", "--head", "feat/conflict"]) == 0
    assert drift.main(["--base", "main", "--head", "feat/conflict", "--strict"]) == 1
