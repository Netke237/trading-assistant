"""#1108: .github/workflows/index-seed-refresh.yml opens a pull request with refreshed seed lists.

Plan docs/superpowers/plans/2026-12-24-index-seed-refresh-plan.md, sections 3 and 5. Static checks:
the workflow itself can only run on GitHub.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml

_WORKFLOW = Path(__file__).resolve().parents[2] / ".github" / "workflows" / "index-seed-refresh.yml"


@pytest.fixture(scope="module")
def workflow() -> dict:
    return yaml.safe_load(_WORKFLOW.read_text(encoding="utf-8"))


def _triggers(workflow: dict) -> dict:
    return workflow[True]           # YAML 1.1 reads the key `on` as a boolean


def _shell_lines(workflow: dict) -> list[str]:
    return [line.strip() for job in workflow["jobs"].values() for step in job["steps"]
            for line in step.get("run", "").splitlines()]


def test_runs_quarterly_and_by_hand_without_forcing(workflow):
    triggers = _triggers(workflow)
    assert [s["cron"] for s in triggers["schedule"]] == ["23 5 8 1,4,7,10 *"]
    force = triggers["workflow_dispatch"]["inputs"]["force"]
    assert force["type"] == "boolean" and force["default"] is False


def test_never_merges(workflow):
    for line in _shell_lines(workflow):
        # commands and API paths only: the label `waiting-merge` is fine
        assert not re.search(r"\bgit\s+merge\b|\bpr\s+merge\b|/merges?\b|--auto\b|mergePullRequest", line), line


def test_pushes_only_the_bot_branch_never_main(workflow):
    lines = _shell_lines(workflow)
    assert [line for line in lines if "git push" in line] == ['git push origin "$branch"']
    assert [line for line in lines if line.startswith("branch=")] == \
        ['branch="bot/index-seed-refresh-$GITHUB_RUN_ID"']


def test_no_expression_is_interpolated_into_shell_text(workflow):
    for line in _shell_lines(workflow):
        assert "${{" not in line, line
