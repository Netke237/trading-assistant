# Coding standards

How code in this repo must be written. The reviewer reads this file: Pocock's `pocock-code-review` checks every change against it, and `/retro` adds to it. Implementers follow it too. Reference material (folders, stores, modules) is in `docs/architecture.md`; process rules (claims, audits, merging) are in `AGENTS.md`.

A mistake that a machine can catch belongs in a test or CI check, not here. This file is for judgement calls.

## 1. The gate: what blocks a change

From `audit_rule` in `docs/superpowers/PROJECT_STATE.json` (that text wins if the two ever differ).

- **A finding blocks only if it can put a wrong number in front of a user or on a broker order, or corrupt persisted data.** Wording, test hygiene, dead code, style, stale records and latent defects with no reachable path do not block.
- **A comment blocks only if it misstates mechanism**: a competent reader acting on it would write a wrong change (what the code does, which function is authoritative, what a guard tests, which failure mode is live, what is safe to change). Worked examples, enumerations and illustrative figures in a limitations or example block do not block, unless they are wrong and no correct statement of the mechanism is nearby.
- **Undecidable means not blocking**: log it against `main`, do not fix it in the branch.
- **Only blocking findings are fixed in an audit's fix commits.** Everything else this file asks for is reported by the review; the author may fix it before the audit starts, never as part of an audit fix.
- **Keep changes auditable**: one layer of the app, or roughly 500 lines, per change. A batch that does not go clean in three audit rounds is too big, not short of a fourth round.

## 2. Numbers

- **Python 3.11 only** for the backend (`.python-version`, Docker, CI). Python 3.12 changes float summation and can alter alert readings.
- **Never regenerate a numerical golden pin to make a test pass**, and never to accommodate an unintended runtime. A pin changes only when the intended result changed, with the reason in the commit and an independent audit.
- **A calculation that exists in both backend and frontend changes in both, in the same change**, with a test on each side (for example the risk check: `check_position_risk` in `backend/app/services/portfolio_risk.py` and `checkTradeRisk` in `frontend/lib/risk.ts`).
- **Missing data is shown as missing, never as zero** (for example "Result unavailable" for an unreadable stored scan result, never zeros).
- **Risk rules are recorded in `docs/architecture.md` and code comments, not in `risk_rules.yaml`**: Settings > Risk rewrites that file on save and drops its comments.

## 3. Saved data

- **Read a store's row in `docs/architecture.md` "Zustand stores" and its file header before changing it.** Several stores deliberately have no `persist()` because the backend is the truth, and some depend on the order of their error handling (`journalStore.ts`).
- **Saved data in the browser.** Some stores use `persist()` with versioned `migrate()` callbacks. When adding a new persisted field, bump the `version` number and add a migration branch; do not rely on Zustand's default merge for breaking shape changes.
- **Never rename an existing storage key.** Key naming is inconsistent today and both forms are live in production with no migration path between them; renaming a key to "fix" this would silently wipe real users' localStorage data on next load.
  - Colon form: `'bamendjou:theme'`, `'bamendjou:alerts'` (chart alerts), `'bamendjou:chart'`, `'bamendjou:drawings'`, `'bamendjou:drawing-prefs'` (Fibonacci switches), `'bamendjou:scan-params'`, `'bamendjou:search-profiles'`, `'bamendjou:structure'`, `'bamendjou:levels'`
  - Hyphen form: `'bamendjou-scan-store'`, `'bamendjou-settings'`, `'bamendjou-watchlist-v1'`, `'bamendjou-watched-contracts-v1'`, `'bamendjou-portfolio-v1'`, `'bamendjou-risk-v1'`, `'bamendjou-alerts-v2'`, `'bamendjou-auto-trade'`
- **New persisted stores use the colon form** (`'bamendjou:<name>'`). The hyphenated keys are grandfathered, not a pattern to copy.
- **Database schema changes, deleting stored data and anything that touches money, broker orders or messages to people are one-way doors** (`docs/agents/board.md`): they wait for Kenneth's merge.

## 4. Frontend

- `npm run typecheck` is clean before every commit.
- **Atoms → Molecules → Organisms**: never skip levels.
- Each component lives in its own folder: `ComponentName/index.tsx` + `ComponentName.module.css`.
- CSS Modules only: no Tailwind, no inline style objects except one-offs.
- **No card shadows**: use `border: 1px solid var(--border-subtle)` instead.
- **No font-weight 600 on form labels**: use `weight={400}`.
- CSS variables come from the global token sheet (`app/globals.css`); never hardcode colours.
- Status tints use `color-mix(in srgb, var(--pass/caution/reject) N%, var(--bg-surface))`.
- Text goes through the primitives `Text`, `Title` and `Data` (`docs/architecture.md` "Primitives").
- Do not remove the inline no-flash theme script in `app/layout.tsx`.

## 5. Phone app and mobile backend

The rules in `docs/architecture.md` "Mobile access" are binding: the four allowed phone writes, the deny list, `MOBILE_API_BASE_URL` never in `.env` or a system variable, `getApiBase()` at use time, push variables never named `MOBILE_*`, the three writer modules. Tests enforce part of this (`__tests__/mobileReadOnly.static.test.ts`, `.network.test.tsx`).

## 6. Tests

- **Tests check behaviour, not the code's own steps.** Assert on what a user or caller sees for a known input (a number, a status, a saved record), not that a function calls another function or that a value equals the same formula copied from the code.
- **Red before green.** A new test must fail before the change, for the reason the plan predicts. If it fails for another reason or already passes, the test or the plan is wrong.
- **Known-answer examples become tests.** When a spec gives one ("this trade on this date must score X"), it is a test with exactly that input and output.
- **Never weaken, skip or delete a failing test to get green**, and never loosen a tolerance without a written reason. Fix the code or stop and report.
- **Sabotage check before the PR**: break the change on purpose (remove the new guard, flip the condition) and confirm the new tests go red. Record it in the PR's evidence.
- **CI checks the PR body and the state file**: `pr-evidence` fails a PR with no `Door:` line, an empty Evidence section, or a screen change without an image or Playwright run (template: `.github/pull_request_template.md`); `state-drift` runs `scripts/state.py`.
- Backend fixtures live in `backend/tests/fixtures/` (OHLCV JSON per symbol). A test that is known to be flaky is logged in `PROJECT_STATE.json`, not silently retried.

## 7. Docs and comments

- **When docs and code disagree, the code wins**: fix the doc in the same change.
- A new rule goes here or into a test or CI check, never into more paragraphs in `AGENTS.md`.
