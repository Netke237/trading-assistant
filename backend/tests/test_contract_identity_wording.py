"""#936 desktop block: the desktop gate (frontend/lib/contractIdentityGate.ts)
words a refused contract exactly as the backend does. The sentences here are the
ones frontend/lib/__tests__/contractIdentityGate.test.ts pins, so the two cannot
drift."""
import pytest

from app.services import linked_reads, phone_order

TAIL = "so it cannot be quoted, tracked or ordered. Run a new scan."


def differs(words):
    return f"This contract's {words} did not match its other saved details, {TAIL}"


@pytest.mark.parametrize("parts,sentence", [
    (["expiry"], differs("expiry")),
    (["expiry", "strike"], differs("strike and expiry")),
    (["right", "symbol", "strike"], differs("symbol, strike and call/put")),
    (["right"], differs("call/put")),
    ([], f"This contract's saved details could not be checked, {TAIL}"),
    (["expiry", "nonsense"], f"This contract's saved details could not be checked, {TAIL}"),
    ("expiry", f"This contract's saved details could not be checked, {TAIL}"),
])
def test_the_desktop_reason_sentences(parts, sentence):
    assert linked_reads.blocked_reason(linked_reads.known_parts(parts)) == sentence


def test_the_desktop_unverified_sentence():
    assert phone_order.IDENTITY_UNCHECKED_MESSAGE == (
        "This scan was saved before contracts were checked, so its contracts "
        "cannot be verified. Run a new scan to trade.")
