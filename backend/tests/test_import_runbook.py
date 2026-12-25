"""#736 S3: every import_tuning_report.py command in the J1 run-book parses with the real CLI, and the
run-book's audit id and refusal texts are the ones the importer uses (no drift between doc and code)."""
from __future__ import annotations

import re
import shlex

import pytest
import yaml

from tests.verdict_fixtures import BACKEND, importer

RUNBOOK = BACKEND.parent / "docs/superpowers/measurements/2026-11-16-j1-run/IMPORT_RUNBOOK.md"
SCRIPT = "import_tuning_report.py"


def invocations() -> list[list[str]]:
    """The argument list of each importer command: the text after the script name up to ``;`` or the end of
    the line, PowerShell variables and ``$(...)`` expressions replaced by a placeholder path."""
    out = []
    in_code = False
    for line in RUNBOOK.read_text(encoding="utf-8").splitlines():
        if line.startswith("```"):
            in_code = not in_code
            continue
        if not in_code or SCRIPT not in line:
            continue
        assert "& $Py" in line, f"an importer command not run as '& $Py ...': {line}"
        tail = line.split(SCRIPT, 1)[1].split(";", 1)[0]
        tail = re.sub(r'"[^"]*\$[^"]*"|\$\([^)]*\)\S*|\$[\w.]+', "PLACEHOLDER", tail)
        out.append(shlex.split(tail))
    return out


def test_the_runbook_has_the_import_and_the_rebind_command():
    cmds = invocations()
    assert len(cmds) == 2
    assert any("--derive-universe" in c for c in cmds) and any("--rebind" in c for c in cmds)


@pytest.mark.parametrize("argv", invocations())
def test_every_runbook_command_parses_with_the_real_cli(argv):
    args = importer().build_parser().parse_args(argv)       # an unknown or renamed flag exits here
    if args.rebind:
        assert args.audit
    else:
        assert args.derive_universe and all((args.summary, args.manifest, args.pinned_commit, args.report_path,
                                             args.pinned_worktree, args.bars_dir, args.bars_hashes,
                                             args.symbols_file))


def test_the_runbook_audit_id_is_a_committed_entry():
    doc = yaml.safe_load((BACKEND / "config/rebind_audits.yaml").read_text())
    ids = {e["id"] for e in doc["audits"]}
    [rebind] = [c for c in invocations() if "--rebind" in c]
    assert rebind[rebind.index("--audit") + 1] in ids


def test_the_refusal_texts_the_runbook_names_are_the_importers():
    text = RUNBOOK.read_text(encoding="utf-8")
    source = (BACKEND / "scripts/import_tuning_report.py").read_text(encoding="utf-8")
    for needle in ("differs from the audited end commit", "member set differs", "0 cells matched", "not clean",
                   "left as it is", "re-bound", "imported", "derivation report"):
        assert needle in text and needle in source, needle
