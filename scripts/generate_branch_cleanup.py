import subprocess, json

# 1. Open PR branches
prs_raw = subprocess.check_output(['gh', 'pr', 'list', '--state', 'open', '--json', 'headRefName'], encoding='utf-8', errors='replace')
open_prs = set(p['headRefName'] for p in json.loads(prs_raw))

# 2. Claims
claims_branches = {'dhr-evidence-exclusion-03ca67ab', 'board/app-audit-rail-destination-parity-630d7589', 'claude/dhr-evidence-exclusion-03ca67ab'}

# 3. Protected
protected = {'main', 'claims', 'HEAD'}.union(open_prs).union(claims_branches)

# 4. Merged branches with SHAs
refs_raw = subprocess.check_output(['git', 'for-each-ref', '--format=%(refname:short) %(objectname)', 'refs/remotes/origin'], encoding='utf-8', errors='replace')
refs = {}
for line in refs_raw.splitlines():
    parts = line.strip().split()
    if len(parts) == 2:
        name = parts[0].replace('origin/', '', 1)
        refs[name] = parts[1]

merged_raw = subprocess.check_output(['git', 'branch', '-r', '--merged', 'origin/main'], encoding='utf-8', errors='replace')
safe_to_delete = []
for line in merged_raw.splitlines():
    line = line.strip()
    if not line or '->' in line:
        continue
    b = line.replace('origin/', '', 1)
    if b not in protected and not any(b == p for p in open_prs):
        sha = refs.get(b)
        if sha:
            safe_to_delete.append((b, sha))

# All remotes
all_remotes_raw = subprocess.check_output(['git', 'branch', '-r'], encoding='utf-8', errors='replace')
all_remotes = []
for line in all_remotes_raw.splitlines():
    line = line.strip()
    if not line or '->' in line:
        continue
    all_remotes.append(line.replace('origin/', '', 1))

kept_unmerged = [b for b in all_remotes if b not in [x[0] for x in safe_to_delete] and b not in protected]

# Write PowerShell script
ps_script_path = 'docs/superpowers/housekeeping/2026-10-21-branch-cleanup.ps1'
with open(ps_script_path, 'w', encoding='utf-8') as f:
    f.write('# Guarded Remote Branch Cleanup Script - 2026-10-21 (#172)\n')
    f.write('# Generated per Kenneth decision on #172 (ticket 28)\n')
    f.write('# Deletes only remote branches whose tip commit is fully in origin/main.\n')
    f.write('# Skips main, claims, active claims, and open PR branches.\n')
    f.write('# Logs every deleted branch and its tip SHA for instant restoration.\n\n')
    f.write('$ErrorActionPreference = "Continue"\n')
    f.write('$logFile = "docs/superpowers/housekeeping/restore-log-2026-10-21.txt"\n')
    f.write('Write-Host "Starting branch cleanup... Logging restore commands to $logFile" -ForegroundColor Cyan\n\n')
    f.write('$branches = @(\n')
    for i, (b, sha) in enumerate(safe_to_delete):
        comma = ',' if i < len(safe_to_delete) - 1 else ''
        f.write(f'  @{{ Name = "{b}"; Sha = "{sha}" }}{comma}\n')
    f.write(')\n\n')
    f.write('$deletedCount = 0\n')
    f.write('$skippedCount = 0\n\n')
    f.write('foreach ($b in $branches) {\n')
    f.write('  $bName = $b.Name\n')
    f.write('  $bSha = $b.Sha\n')
    f.write('  $currentSha = (git rev-parse -q --verify "origin/$bName" 2>$null)\n')
    f.write('  if (-not $currentSha) {\n')
    f.write('    Write-Host "[GONE] $bName already deleted." -ForegroundColor Gray\n')
    f.write('    continue\n')
    f.write('  }\n')
    f.write('  if ($currentSha.Trim() -ne $bSha) {\n')
    f.write('    Write-Host "[SKIP] $bName moved (expected $bSha, found $currentSha)." -ForegroundColor Yellow\n')
    f.write('    $skippedCount++\n')
    f.write('    continue\n')
    f.write('  }\n')
    f.write('  # Verify ancestor again\n')
    f.write('  git merge-base --is-ancestor "origin/$bName" origin/main\n')
    f.write('  if ($LASTEXITCODE -ne 0) {\n')
    f.write('    Write-Host "[SKIP] $bName is no longer an ancestor of origin/main." -ForegroundColor Yellow\n')
    f.write('    $skippedCount++\n')
    f.write('    continue\n')
    f.write('  }\n')
    f.write('  Write-Host "[DELETE] $bName ($($bSha.Substring(0,8)))..." -ForegroundColor Green\n')
    f.write('  git push origin --delete "$bName"\n')
    f.write('  if ($LASTEXITCODE -eq 0) {\n')
    f.write('    Add-Content -Path $logFile -Value "git push origin ${bSha}:refs/heads/${bName}"\n')
    f.write('    $deletedCount++\n')
    f.write('  } else {\n')
    f.write('    Write-Host "[FAIL] Could not delete $bName." -ForegroundColor Red\n')
    f.write('  }\n')
    f.write('}\n\n')
    f.write('Write-Host "Cleanup complete: $deletedCount deleted, $skippedCount skipped." -ForegroundColor Cyan\n')

# Write Markdown documentation
md_path = 'docs/superpowers/housekeeping/2026-10-21-branch-cleanup.md'
with open(md_path, 'w', encoding='utf-8') as f:
    f.write('# Remote Branch Cleanup, Verified 2026-10-21 (#172)\n\n')
    f.write('Per Kenneth\'s 2026-10-15 decision on issue #172 (ticket 28):\n')
    f.write('- Fully merged branches are deleted via a guarded PowerShell script.\n')
    f.write('- Skipped: `main`, `claims`, active claims, open PR branches.\n')
    f.write(f'- Total safe to delete: **{len(safe_to_delete)}** branches.\n')
    f.write(f'- Kept unmerged: **{len(kept_unmerged)}** branches (kept per recommendation 2A).\n')
    f.write(f'- Protected / Open PRs: **{len(protected)}** branches.\n\n')
    f.write('## Execution\n\n')
    f.write('Run the script from repo root in PowerShell:\n')
    f.write('```powershell\n')
    f.write('.\\docs\\superpowers\\housekeeping\\2026-10-21-branch-cleanup.ps1\n')
    f.write('```\n\n')
    f.write('Every deleted branch and its tip SHA is logged to `docs/superpowers/housekeeping/restore-log-2026-10-21.txt` for instant restoration if ever needed.\n')

print('Generated script and markdown successfully.')
