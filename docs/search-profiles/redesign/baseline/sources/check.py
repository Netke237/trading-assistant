"""Reconcile immutable P00.1 evidence. Run with Python 3.11 in a full clone."""
import csv
import re
from generate import HERE, BASE, INDEX, AUDIT, RUNTIME, git, paths, index_delta, structure


def check_paths():
    changed = set().union(*(git('diff', '--no-renames', '--name-only', rev, BASE)
                            .splitlines() for rev in (INDEX, AUDIT, RUNTIME)))
    rows = list(csv.DictReader((HERE / 'paths.csv').read_text().splitlines()))
    paths = {r['path']: r['owner'] for r in rows}
    if set(paths) != changed or len(paths) != len(rows):
        raise SystemExit(f'Duplicate or missing paths: {changed ^ paths.keys()}')
    if paths['backend/app/services/scan_report_lifecycle.py'] != 'I07 I08':
        raise SystemExit('Phone projection needs both report and mobile coverage')
    for path, owner in paths.items():
        if not re.fullmatch(r'(?:I(?:0[1-9]|1[0-7]) ?)+|X-(docs|tests|tools|shared)', owner):
            raise SystemExit(f'Unclassified: {path}')
    print(f'{len(paths)} changed paths reconciled')


def check_index():
    if (HERE / '../../source-index.csv').read_text() != git(
            'show', f'{BASE}:docs/search-profiles/redesign/source-index.csv'):
        raise SystemExit('Historical index edited')
    rows = list(csv.DictReader((HERE / '../../source-index.csv').read_text().splitlines()))
    blobs = {p: m.split()[2] for m, p in (line.split('\t', 1)
             for line in git('ls-tree', '-r', INDEX).splitlines())}
    if len(rows) != 5686 or len({r['source'] for r in rows}) != 679:
        raise SystemExit('Historical index coverage changed')
    for row in rows:
        if blobs.get(row['source']) != row['blob']:
            raise SystemExit(f"Wrong historical blob: {row['source']}")
    for name, make in [('paths', paths), ('index', index_delta)]:
        if (HERE / f'{name}.csv').read_text() != make():
            raise SystemExit(f'{name}.csv drift')
    print('Historical index and classification verified')


def check_structure():
    rows = list(csv.DictReader((HERE / 'structure.csv').read_text().splitlines()))
    if not any('TradeCardScreen' in r['id'] and r['change'] == 'added' for r in rows):
        raise SystemExit('Missing new phone card')
    if structure() != (HERE / 'structure.csv').read_text():
        raise SystemExit('Prior audit reconciliation drift')


if __name__ == '__main__':
    check_paths()
    check_index()
    check_structure()
