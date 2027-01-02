/**
 * @jest-environment node
 *
 * #938 / #1122: who reads the horizon contract. It shapes a scan request and
 * nothing else: no order, arm, send or phone module may read it. A new reader
 * belongs in READERS only if it is a scan-request path.
 */
import * as fs from 'fs';
import * as path from 'path';
import * as ts from 'typescript';

const ROOT = path.resolve(__dirname, '..');
const TREES = ['app', 'components', 'lib', 'types'];

const CONTRACT_NAMES = [
  'resolveHorizon', 'readHorizon', 'horizonSettingsWire', 'resolveEngineSettings', 'horizon_settings',
];

const READERS = [
  'components/organisms/RunScanButton/index.tsx',
  'components/organisms/SavedScanReportInspector/index.tsx',
  'lib/currentScanReportInputs.ts',
  'lib/horizonPresets.ts',
  'lib/resolveOptionsScanRequest.ts',
  'lib/resolveStockScanRequest.ts',
  'lib/scanScheduleResolve.ts',
  'lib/searchProfileSnapshot.ts',
  'lib/stockScan.ts',
];

/** Modules that order, arm, send, or belong to the phone app. */
const ACTING = /order|autotrade|arm|send|broker|phone|mobile/i;

const relative = (file: string) => path.relative(ROOT, file).split(path.sep).join('/');

function sourcesUnder(directory: string): string[] {
  return fs.readdirSync(directory, { withFileTypes: true }).flatMap((entry) => {
    const full = path.join(directory, entry.name);
    if (entry.isDirectory()) return entry.name === '__tests__' ? [] : sourcesUnder(full);
    return /\.tsx?$/.test(entry.name) && !/\.(test|d)\.tsx?$/.test(entry.name) ? [full] : [];
  });
}

/** True when the code as it runs names the contract: comments and types are gone. */
function readsContract(file: string): boolean {
  const { outputText } = ts.transpileModule(fs.readFileSync(file, 'utf8'), {
    fileName: file,
    compilerOptions: {
      module: ts.ModuleKind.ESNext,
      target: ts.ScriptTarget.ES2022,
      jsx: ts.JsxEmit.ReactJSX,
      isolatedModules: true,
    },
  });
  let found = false;
  const visit = (node: ts.Node) => {
    if ((ts.isIdentifier(node) || ts.isStringLiteralLike(node)) && CONTRACT_NAMES.includes(node.text)) found = true;
    ts.forEachChild(node, visit);
  };
  visit(ts.createSourceFile('compiled.js', outputText, ts.ScriptTarget.ES2022, true, ts.ScriptKind.JS));
  return found;
}

const files = TREES.flatMap((tree) => sourcesUnder(path.join(ROOT, tree)));
const readers = files.filter(readsContract).map(relative).sort();

it('only the builders, the schedule resolver, the run paths, Step 3 inputs and the profile snapshot read the resolved horizon; no order, arm, send or phone module does', () => {
  // The acting modules are in the scan, or refusing them would prove nothing.
  expect(files.map(relative).filter((f) => ACTING.test(f))).toEqual(expect.arrayContaining([
    'lib/directOrder.ts',
    'lib/stockDirectSend.ts',
    'components/organisms/AutoTradeArm/index.tsx',
    'components/organisms/StockSendDialog/index.tsx',
    'lib/mobile/phoneOrders.ts',
  ]));
  expect(readers.filter((f) => ACTING.test(f))).toEqual([]);
  expect(readers).toEqual(READERS);
});
