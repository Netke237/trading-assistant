"""INCOME-STAGE2-STUDY T6 (#1153): the committed data passes the real-run input checks."""
from app.services import income_validation_data as ivd

REAL_RUN_START = "2009-01-01"
REAL_RUN_END = "2026-12-31"


def test_committed_macro_data_passes_real_run_verification_and_coverage():
    """The checks a DSN run makes before reading a bar, on the committed data."""
    macro = ivd.load_macro_events(ivd.DEFAULT_MACRO_DIR, verify=True)
    assert macro.manifest_verified is True
    assert ivd.check_macro_coverage(macro, REAL_RUN_START, REAL_RUN_END) == []
    # One day past the archive is refused, so the runbook's --end limit is real.
    assert ivd.check_macro_coverage(macro, REAL_RUN_START, "2027-01-01") != []
