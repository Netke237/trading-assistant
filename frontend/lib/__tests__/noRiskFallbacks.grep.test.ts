/**
 * MOBILE-P0 T3b: nothing in frontend/lib or frontend/components may invent a
 * risk number. Fails on `|| 100_000`, `= 100_000` / `= 100000` and on any
 * DEFAULT_LIMITS use, outside the definition in lib/riskStore.ts and test
 * files. T3b-2 extends the scan to app/ (the Settings RiskForm included).
 */
import * as fs from 'fs';
import * as path from 'path';

const ROOT = path.resolve(__dirname, '..', '..');
const ALLOWLIST = new Set<string>(['lib/riskStore.ts']); // DEFAULT_LIMITS shape placeholder + migrate

function walk(dir: string, out: string[] = []): string[] {
  for (const e of fs.readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, e.name);
    if (e.isDirectory()) {
      if (e.name === '__tests__' || e.name === 'node_modules') continue;
      walk(full, out);
    } else if (/\.(ts|tsx)$/.test(e.name) && !/\.test\.(ts|tsx)$/.test(e.name)) {
      out.push(full);
    }
  }
  return out;
}

const PATTERNS: [string, RegExp][] = [
  ['|| 100_000', /\|\|\s*100_?000\b/],
  ['= 100_000', /=\s*100_?000\b/],
  ['DEFAULT_LIMITS', /\bDEFAULT_LIMITS\b/],
];

describe('no risk-number fallbacks', () => {
  const files = [
    ...walk(path.join(ROOT, 'lib')),
    ...walk(path.join(ROOT, 'components')),
    ...walk(path.join(ROOT, 'app')),
  ];

  it('scans a non-trivial file set', () => expect(files.length).toBeGreaterThan(50));

  it.each(PATTERNS)('no %s', (_label, re) => {
    const hits: string[] = [];
    for (const f of files) {
      const rel = path.relative(ROOT, f).split(path.sep).join('/');
      if (ALLOWLIST.has(rel)) continue;
      fs.readFileSync(f, 'utf8').split(/\r?\n/).forEach((line, i) => {
        if (re.test(line)) hits.push(`${rel}:${i + 1}: ${line.trim()}`);
      });
    }
    expect(hits).toEqual([]);
  });
});
