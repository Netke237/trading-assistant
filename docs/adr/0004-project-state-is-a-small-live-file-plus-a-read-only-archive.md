# 0004 — The project state file is a small live file plus a read-only archive

- Status: accepted
- Date: 2026-12-16
- Decided by: Kenneth (workflow proposal, recommendations 1 and 4)

## Context

`PROJECT_STATE.json` had grown to 2.3 MB and was rendered at every session start, so every session paid for history it never needed.

## Decision

`docs/superpowers/PROJECT_STATE.json` (the live file, under 100 KB) keeps the `audit_rule`, the active target, unmerged and unaudited work, and everything new. Finished history moves, unchanged, into `docs/superpowers/archive/PROJECT_STATE-history-*.json`, listed in the live file's `archive_files`. `scripts/state.py` reads both as one state, so every probe still runs; only the display hides archived entries. Archive files are never edited or deleted. Binding decisions become short ADRs here; work status lives in GitHub issues. `scripts/state_archive.py` does the moving.
