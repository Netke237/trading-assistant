# ALERT-TEXT-HELD-PR — held-back PR alert text (spec #974)

**Spec:** GitHub issue #974 (the tracking issue). **Phase id:** `ALERT-TEXT-HELD-PR`. **Door:** one-way (messages sent to people: the text of a Telegram alert to Kenneth). Kenneth gave his explicit ok in chat on 2026-12-18 to cut tickets and build up to the PR; he merges.

## Problem

`scripts/board_watch.py` sends one Telegram line per open PR labelled `waiting-merge`. Without `door:one-way` the line reads `Waits for your merge (a self-merge condition failed)`. Since the first-week rule for scheduled runs (PR #931) a PR can be held back although every self-merge condition passed, so the claim "a condition failed" is often false.

## Change (the whole of it)

1. `scripts/board_watch.py`, PR loop in `compute_events` (currently line 247): the non-one-way `lead` becomes exactly
   `Waits for your merge (reason in the PR comment)`.
   Unchanged: the one-way `lead` (`ONE-WAY DOOR, waits for your merge`), the event key `merge:<n>`, the kind `merge`, the rest of the line (`: PR #<n> <title>\n<url>`), which PRs trigger an event, the once-only store.
2. `docs/agents/board-watch.md`, "What he gets" table: the `ONE-WAY DOOR` row's parenthesis names the other text instead of "worded differently": `(A waiting-merge PR without door:one-way is sent as "Waits for your merge (reason in the PR comment)".)`.

Nothing else. Not touched: `board.md`, `triage-labels.md` (their "a self-merge condition failed" lines describe the label, not the alert, and the spec puts `board.md` out of scope), labels, the door rule, the workflow file in `.github/`.

Migration note: the event key does not change, so a PR already announced under the old text is not re-sent. Intended (the spec keeps "same once-only behaviour").

## Tests (written first, seen red)

In `backend/tests/test_board_watch.py`, next to `test_waiting_merge_prs_only_and_one_way_is_flagged`:

- `test_held_back_two_way_pr_points_to_the_pr_comment`: a PR with `waiting-merge` only → its event line contains `Waits for your merge (reason in the PR comment)` and does not contain `self-merge condition failed`; key is `merge:<n>`, kind `merge`.
- `test_one_way_pr_text_is_unchanged`: a PR with `waiting-merge` + `door:one-way` → its event line equals exactly `ONE-WAY DOOR, waits for your merge: PR #<n> <title>\n<url>`.

Sabotage check (in the code audit): put the old wording back → the first test goes red; change the one-way wording → the second goes red.

Run: `cd backend && pytest tests/test_board_watch.py` on Python 3.11, then the full file set CI runs for this script.

## Tickets

One ticket (size S is the whole spec; one string, one doc row, two tests): `ALERT-TEXT-HELD-PR-T1`, sub-issue of #974, no blockers.

## Acceptance

- [ ] The two tests above exist, were red before the change, are green after.
- [ ] `docs/agents/board-watch.md` names the new text.
- [ ] `cd backend && pytest tests/test_board_watch.py` green on Python 3.11.
- [ ] Plan audit clean; one `/pocock-code-review`; code audit clean (`audit_rule`), with the sabotage check.
- [ ] PR with `Closes #974`, `Door: one-way (messages to people)`, labels `door:one-way` + `waiting-merge`; Kenneth merges.

## Gate note for auditors

`audit_rule` blocks only wrong numbers in front of a user / on a broker order, or corrupt persisted data. This change has no numbers and writes no data except the unchanged state comment. The relevant reachable failures are therefore: a wrong or missing alert (the event not produced, a changed key causing a re-send or a lost send, the one-way text changing), and the state comment format changing. Report those; not wording taste.
