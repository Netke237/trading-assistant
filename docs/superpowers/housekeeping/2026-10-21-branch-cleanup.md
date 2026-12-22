# Remote Branch Cleanup, Verified 2026-10-21 (#172)

Per Kenneth's 2026-10-15 decision on issue #172 (ticket 28):
- Fully merged branches are deleted via a guarded PowerShell script.
- Skipped: `main`, `claims`, active claims, open PR branches.
- Total safe to delete: **212** branches.
- Kept unmerged: **38** branches (kept per recommendation 2A).
- Protected / Open PRs: **25** branches.

## Execution

Run the script from repo root in PowerShell:
```powershell
.\docs\superpowers\housekeeping\2026-10-21-branch-cleanup.ps1
```

Every deleted branch and its tip SHA is logged to `docs/superpowers/housekeeping/restore-log-2026-10-21.txt` for instant restoration if ever needed.
