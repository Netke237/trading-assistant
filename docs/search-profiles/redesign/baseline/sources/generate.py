"""Generate source and structural deltas against the integration revision."""
import csv
import io
import re
from pathlib import Path
import subprocess

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[4]
BASE = 'b259173c1cd6a2a5d9a4f6548822ca57d5817cb0'
INDEX = '3ec716fbdc5302d2bd3759a9671ab60f1c1b49ae'
AUDIT = '00b4ab54069e2a43e0a66cd1f183f5fa2347f336'
RUNTIME = '27fe5182a90ae1b40bee53bdf01484b92dab136c'


def git(*args):
    return subprocess.check_output(['git', *args], cwd=ROOT, text=True)


# Ordered by specificity. A path's primary review boundary isn't exhaustive.
OWNERS = {
    'X-docs': r'^docs/|^[^/]+\.md$',
    'X-tools': r'^\.(agents|claude|github|git)|^scripts/|^start-backend',
    'X-tests': r'/(tests|__tests__|__mocks__|test-utils|testSupport|e2e|fixtures)/|\.(test|spec)\.|/pytest.ini|/playwright\.|/make-passkey-fixtures',
    'X-shared': r'/dashboard/|^frontend/app/layout|MinWidthGate|StatusDot|CollapsibleSection|SectionCard|TableRow|/Toast/|NavItems|/TopBar|primitives/|formatOrdinal|styles/|useClientNow',
    'I01 I10': 'ContextRail/QuickLook',
    'I01 I17': 'searchProfileValidation|strategyScanValidation|regimeFetchOrder',
    'I10 I12': 'paperTrade|StockPositionCard|position-card',
    'I07 I08': 'scan_report_lifecycle',
    'I01 I06': 'step-3-direction',
    'I01 I15 I16': '/settings/',
    'I01 I16': r'index_lists|index_membership|sp500|ndx100|dow30|sector|universe',
    'I08 I10': 'mobile/order|phone_order|phoneorder|phone_trade_card|tradier_paper',
    'I08': 'scan_?job|manual_run_view|scheduled_run_view|mobile/scan',
    'I14': r'cli/|push|notif|mobile_auth|passkey|schedule_scan|scan_?schedule|scheduling_tz',
    'I13': 'actionNeeded|alert|strategy[-_]?watch|BellPanel',
    'I12': 'staleCurve|syncStatus|tradingDay|portfolio|position|journal|tradestats|pnl|performance|exitreason|earningsOverride|daily_risk',
    'I14 I17': 'mobile|/m/|/m-sw',
    'I05': 'step-4-prebreakout|/setup',
    'I04': 'method(compare|pick)selector|step-4-stocks|step-6-backtest|stock_?scan|stockdomain|stockmethod|backtestworkspace|freshbacktest|originalbacktest',
    'I10': '/calendar/|barrierrace|step-[567]|broker|trade_?card|risk|order|send|trad(e|ing)_?plan|auto_?trad|submission|reward|stopdistance|heston|trackingreview',
    'I03': r'/scan\.py|contract|optionsscan|strike',
    'I02': 'stock_scorer|confidence(badge|text|threshold)|scorer_research',
    'I16': 'confidence|histor|ingest|edgar|tiingo|provider|config_?health|alpaca|data_sources|data_checks|ohlcv',
    'I15': 'tuning|verdict|cell|horizon|strategy|tune_|options_profiles|settings|backtest',
    'I06': 'scanreport|pipelineinspector|savedscan',
    'I09': 'statusTooltips|scanContextFromResult|ranking|rankdelta|earnings|event|scanfunnel|scanage|pagination|symbolheader|statusbadge|watchstar|candidatenav|fundamentalhealth|validation',
    'I11': 'chart|analysis|drawing|indicator|watchlist',
    'I01': 'symbols|regime|screener|search_?profile|scanparams|market|runscan|stepnav|sentiment',
    'I17': r'legacyUpload|theme|isPlainObject|migrations|store|/types/|/models/|/schemas/|config|storage|api|main.py|\.env|requirements|/lib/.*persist',
}
OWNERS = {k: re.compile(v, re.I) for k, v in OWNERS.items()}


def tree(rev):
    return {p: m.split()[2] for m, p in (line.split('\t', 1)
            for line in git('ls-tree', '-r', rev).splitlines())}


def paths():
    base = tree(BASE)
    prior = [tree(rev) for rev in (INDEX, AUDIT, RUNTIME)]
    out = io.StringIO()
    writer = csv.writer(out, lineterminator='\n')
    writer.writerow(['path', 'owner', 'index', 'audit', 'runtime', 'base_blob'])
    for p in sorted(set(base).union(*prior)):
        status = ['=' if ref.get(p) == base.get(p) else
                  'A' if p not in ref else 'D' if p not in base else 'M' for ref in prior]
        if status != ['='] * 3:
            owner = next((k for k, regex in OWNERS.items() if regex.search(p)), '?')
            writer.writerow([p, owner, *status, base.get(p, '')])
    return out.getvalue()


def index_delta():
    old, base = tree(INDEX), tree(BASE)
    scope = re.compile(r'(backend/app/.*\.py|frontend/(app|components|lib|types)/.*\.tsx?|'
                       r'backend/config/(contract_rules|risk_rules|scoring_rules|strategy_params)\.yaml)$')
    excluded = re.compile(r'/(fixtures|dev|__test-crash|__tests__)/|\.test\.')
    def census(blobs):
        return {p for p in blobs if scope.match(p) and not excluded.search(p)}
    indexed = {r['source'] for r in csv.DictReader((HERE / '../../source-index.csv').read_text().splitlines())}
    if census(old) != indexed:
        raise SystemExit(f'Index boundary mismatch: {indexed ^ census(old)}')
    out = io.StringIO()
    writer = csv.writer(out, lineterminator='\n')
    writer.writerow(['source', 'old_blob', 'base_blob'])
    for p in sorted(indexed | census(base)):
        if old.get(p) != base.get(p):
            writer.writerow([p, old.get(p), base.get(p)])
    return out.getvalue()


def structure():
    """Replay the Lane A structural generator on a temporary Git snapshot."""
    import json
    import os
    import tarfile
    import tempfile

    lane = 'docs/superpowers/audits/app-audit/APP-AUDIT-INVENTORY'
    generator = f'{lane}/generate-source-inventory.cjs'
    original = json.loads(git('show', f'{BASE}:{lane}/inventory.json'))
    if original['source_baseline'] != AUDIT:
        raise SystemExit('Unexpected Lane A baseline')
    with tempfile.TemporaryDirectory() as tmp:
        snapshot = Path(tmp)
        archive = subprocess.check_output([
            'git', 'archive', BASE, 'frontend', 'backend/config', '.python-version',
            generator, f'{lane}/source-annotations.json'], cwd=ROOT)
        with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
            tar.extractall(snapshot, filter='data')
        (snapshot / 'frontend/node_modules').symlink_to(ROOT / 'frontend/node_modules')
        tool = snapshot / generator
        tool.write_text(tool.read_text().replace(AUDIT, BASE))
        env = dict(os.environ, GIT_DIR=git('rev-parse', '--absolute-git-dir').strip(),
                   GIT_WORK_TREE=tmp)
        subprocess.run(['node', tool], cwd=tmp, env=env, check=True)
        current = json.loads((snapshot / lane / 'inventory.json').read_text())

    print('Pending discovery', current['pending_discovery'])

    def by_id(inv):
        native = [n for d in inv['definitions'] for n in d['native_surfaces']]
        return {r['id']: r for r in inv['route_entries'] + inv['definitions'] + native}

    old, new = by_id(original), by_id(current)
    out = io.StringIO()
    writer = csv.writer(out, lineterminator='\n')
    writer.writerow(['id', 'change', 'prior_line', 'base_line'])
    for key in sorted(old.keys() | new.keys()):
        change = ('added' if key not in old else 'removed' if key not in new else
                  'same' if old[key] == new[key] else 'changed')
        writer.writerow([key, change, old.get(key, {}).get('line'), new.get(key, {}).get('line')])
    return out.getvalue()


if __name__ == '__main__':
    for name, make in [('paths', paths), ('index', index_delta), ('structure', structure)]:
        (HERE / f'{name}.csv').write_text(make())
