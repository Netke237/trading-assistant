"""scripts/check_pr_evidence.py: the PR evidence check (.github/workflows/pr-evidence.yml).

Pure text in, verdict out: no network, no git.
"""
from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

_SCRIPT = Path(__file__).parent.parent.parent / "scripts" / "check_pr_evidence.py"
_spec = importlib.util.spec_from_file_location("check_pr_evidence", _SCRIPT)
m = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(m)  # type: ignore[union-attr]

TEMPLATE = _SCRIPT.parent.parent / ".github" / "pull_request_template.md"

GOOD_EVIDENCE = (
    "- Acceptance: gate rejects a bad quote -> test_gate_rejects_bad_quote\n"
    "- Red before, green after: failed with KeyError, now 12 passed\n"
)


def body(door="Door: two-way", evidence=GOOD_EVIDENCE, extra=""):
    return f"## Summary\n\nstuff\n\n## Evidence\n\n{evidence}\n## Merge Danger\n\n{door}\n{extra}"


def ok(b, files=()):
    return m.check(b, list(files))


def test_good_docs_only_pr_passes():
    passed, msgs = ok(body(), ["docs/agents/board.md"])
    assert passed and msgs == []


def test_github_only_pr_needs_no_screenshot():
    assert ok(body(door="Door: one-way (CI checks in .github)"),
              [".github/workflows/x.yml", "scripts/y.py"])[0]


@pytest.mark.parametrize("door", [
    "Door: two-way", "**Door:** two-way", "**Door:** one-way (database schema)",
    "- Door: One-Way (money)",
])
def test_door_forms_accepted(door):
    assert ok(body(door=door))[0]


@pytest.mark.parametrize("door", [
    "", "Door: <fill in: two-way, or one-way>", "Door: <one-way or two-way>",
    "Door: one-way", "Door: one-way ()", "Door: one-way or two-way",
    "Door: maybe",
])
def test_bad_door_fails(door):
    passed, msgs = ok(body(door=door))
    assert not passed and any("Door" in x for x in msgs)


def test_door_inside_html_comment_does_not_count():
    passed, msgs = ok(body(door="<!-- Door: two-way -->"))
    assert not passed


def test_missing_evidence_section_fails():
    passed, msgs = ok("## Summary\nx\n\nDoor: two-way\n")
    assert not passed and any("Evidence" in x for x in msgs)


@pytest.mark.parametrize("ev", ["", "\n\n", "n/a", "TBD", "- tests pass", "ok"])
def test_empty_or_thin_evidence_fails(ev):
    assert not ok(body(evidence=ev))[0]


@pytest.mark.parametrize("ev", [
    "- **After:** <fill in: output>\n" + GOOD_EVIDENCE,
    GOOD_EVIDENCE + "TODO add the screenshot\n",
    "- **Before:** <screenshot/output/failing test run>\n" + GOOD_EVIDENCE,
])
def test_placeholder_in_evidence_fails(ev):
    passed, msgs = ok(body(evidence=ev))
    assert not passed and any("placeholder" in x for x in msgs)


def test_evidence_heading_variants_and_end_at_next_heading():
    b = "### Evidence\n" + GOOD_EVIDENCE + "\n### Other\n<fill in: later>\n\nDoor: two-way\n"
    assert ok(b)[0]  # the placeholder is outside the Evidence section


def test_unfilled_template_fails():
    passed, msgs = ok(TEMPLATE.read_text(encoding="utf-8"))
    assert not passed and len(msgs) >= 2


SCREEN = ["frontend/app/(frame)/screener/page.tsx"]


def test_screen_change_without_image_fails():
    passed, msgs = ok(body(), SCREEN)
    assert not passed and any("Screen" in x for x in msgs)


@pytest.mark.parametrize("proof", [
    "![step 4](https://github.com/user-attachments/assets/abc)",
    '<img width="300" src="https://example.com/a.png">',
    "Playwright run: npx playwright test mobile.spec.ts, 14 passed",
    "https://github.com/Netke237/trading-assistant/actions/runs/1/screenshot.png",
])
def test_screen_change_with_proof_passes(proof):
    assert ok(body(evidence=GOOD_EVIDENCE + proof + "\n"), SCREEN)[0]


def test_the_word_screenshot_alone_is_not_proof():
    assert not ok(body(evidence=GOOD_EVIDENCE + "I took a screenshot.\n"), SCREEN)[0]


def test_image_outside_evidence_section_is_not_proof():
    b = body(extra="![x](https://example.com/a.png)")
    assert not ok(b, SCREEN)[0]


def test_screens_optout_needs_a_reason():
    good = GOOD_EVIDENCE + "Screens: no visible change - type-only refactor\n"
    assert ok(body(evidence=good), SCREEN)[0]
    bare = GOOD_EVIDENCE + "Screens: no visible change -\n"
    assert not ok(body(evidence=bare), SCREEN)[0]


@pytest.mark.parametrize("path", [
    "frontend/lib/risk.ts", "frontend/app/(frame)/x/__tests__/a.test.tsx",
    "frontend/components/atoms/Button/Button.test.tsx", "frontend/e2e/a.spec.ts",
    "frontend/package.json", "backend/app/x.py", "docs/a.md",
    "frontend/app/(frame)/screener/scanThresholds.ts",
])
def test_non_screen_paths_never_trigger_screen_rule(path):
    assert not m.is_screen_file(path)
    assert ok(body(), [path])[0]


@pytest.mark.parametrize("path", [
    "frontend/app/page.tsx", "frontend/components/atoms/Button/index.tsx",
    "frontend/components/atoms/Button/Button.module.css", "frontend/app/globals.css",
])
def test_screen_paths_trigger(path):
    assert m.is_screen_file(path)


@pytest.mark.parametrize("kw", [
    {"author": "dependabot[bot]"}, {"author_type": "Bot"},
])
def test_bot_prs_are_skipped_even_with_empty_body(kw):
    passed, msgs = m.check("", SCREEN, **kw)
    assert passed and "Skipped" in msgs[0]


def test_branch_name_never_grants_a_skip():
    # Audit round 1: a human PR on a branch called dependabot/... must still be checked.
    with pytest.raises(TypeError):
        m.check("", SCREEN, author="Netke237", head_ref="dependabot/evil")
    assert not m.check("", SCREEN, author="Netke237", author_type="User")[0]


def test_human_with_empty_body_fails():
    assert not m.check("", [], author="Netke237", author_type="User")[0]


def test_cli_exit_codes(tmp_path):
    bf, ff = tmp_path / "b.txt", tmp_path / "f.txt"
    ff.write_text("docs/a.md\n", encoding="utf-8")
    bf.write_text(body(), encoding="utf-8")
    assert m.main(["--body-file", str(bf), "--files-file", str(ff)]) == 0
    bf.write_text("nothing here", encoding="utf-8")
    assert m.main(["--body-file", str(bf), "--files-file", str(ff)]) == 1
