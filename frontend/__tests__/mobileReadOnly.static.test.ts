/**
 * @jest-environment node
 *
 * The phone app is read-only (MOBILE-P1b B7, #765). Starting from every module
 * of the mobile tree, this follows every local import that survives
 * compilation (`import type` is erased) and refuses:
 *
 * - a desktop store (`portfolioStore` and the rest), the persisted theme store,
 *   lib/syncStatus.ts, lib/legacyUpload.ts, lib/api.ts (the phone reuses its
 *   types only), a broker, auto-trade or order-dialog module;
 * - a package that is not on the short list below (so no `zustand` store under
 *   any other name);
 * - a request method, or another way to send data, anywhere but in the four
 *   writer modules: lib/mobile/passkey.ts, whose one request goes to
 *   /api/mobile-auth/, and lib/mobile/scanJobs.ts (MOBILE-P2-SCAN-JOBS T6),
 *   whose one request goes to /api/scan-jobs and writes with POST only, and
 *   lib/mobile/pushSubscribe.ts (MOBILE-P2-SCAN-JOBS T7), whose one request goes
 *   to /api/push and writes with POST or DELETE to /api/push/subscribe only, and
 *   lib/mobile/phoneOrders.ts (MOBILE-P3-PAPER-TRADE T6), whose one request goes
 *   to /api/phone-orders and writes with POST only, to the five paths below (its reads
 *   are the order list, one status and the order check). Its passkey
 *   step-up helper (T7) is in passkey.ts and makes no request itself.
 */
import * as fs from 'fs';
import * as path from 'path';
import * as ts from 'typescript';

const ROOT = path.resolve(__dirname, '..');
const TREE = ['app/(mobile)', 'components/mobile', 'lib/mobile'];
const PACKAGES = ['react', 'react/jsx-runtime', 'lightweight-charts'];
const PASSKEY = 'lib/mobile/passkey.ts';
const SCAN_JOBS = 'lib/mobile/scanJobs.ts';
const PUSH = 'lib/mobile/pushSubscribe.ts';
const ORDERS = 'lib/mobile/phoneOrders.ts';
const WRITERS = [PASSKEY, SCAN_JOBS, PUSH, ORDERS];

/** The stores the plan names; any other `*Store` module is refused as well. */
const NAMED_STORES = [
  'lib/portfolioStore.ts', 'lib/watchlistStore.ts', 'lib/watchedContractsStore.ts',
  'lib/riskStore.ts', 'lib/alertStore.ts', 'lib/searchProfilesStore.ts',
];

const FORBIDDEN: ReadonlyArray<[string, RegExp]> = [
  ['desktop store', /Store(\/index)?\.tsx?$/],
  ['persisted theme store', /^lib\/theme\.ts$/],
  ['desktop sync', /^lib\/(syncStatus|legacyUpload)\.ts$/],
  ['desktop API client (types only)', /^lib\/api\.ts$/],
  ['desktop hydration', /^components\/(.*\/)?(StoreHydration|InitStores|ThemeProvider)\//],
  ['broker, auto-trade or order module',
    /broker|auto-?trade|directorder|directsend|senddialog|armbooking|papertrade|stockexecution|stockscan|dialog/i],
];

const forbidden = (file: string): string | null =>
  FORBIDDEN.find(([, pattern]) => pattern.test(file))?.[0] ?? null;

const relative = (file: string) => path.relative(ROOT, file).split(path.sep).join('/');

function sourcesUnder(directory: string): string[] {
  return fs.readdirSync(directory, { withFileTypes: true }).flatMap((entry) => {
    const full = path.join(directory, entry.name);
    if (entry.isDirectory()) return entry.name === '__tests__' ? [] : sourcesUnder(full);
    return /\.tsx?$/.test(entry.name) && !/\.test\.tsx?$/.test(entry.name) ? [full] : [];
  });
}

/** The module as it runs: type-only imports are gone. */
function compiled(file: string): ts.SourceFile {
  const { outputText } = ts.transpileModule(fs.readFileSync(file, 'utf8'), {
    fileName: file,
    compilerOptions: {
      module: ts.ModuleKind.ESNext,
      target: ts.ScriptTarget.ES2022,
      jsx: ts.JsxEmit.ReactJSX,
      isolatedModules: true,
    },
  });
  return ts.createSourceFile('compiled.js', outputText, ts.ScriptTarget.ES2022, true, ts.ScriptKind.JS);
}

function visit(node: ts.Node, each: (node: ts.Node) => void): void {
  each(node);
  ts.forEachChild(node, (child) => visit(child, each));
}

/** Every module specifier the compiled code loads. */
function importsOf(file: string): string[] {
  const found: string[] = [];
  visit(compiled(file), (node) => {
    let specifier: ts.Node | undefined;
    if (ts.isImportDeclaration(node) || ts.isExportDeclaration(node)) {
      specifier = node.moduleSpecifier;
    } else if (ts.isCallExpression(node)
      && (node.expression.kind === ts.SyntaxKind.ImportKeyword || node.expression.getText() === 'require')) {
      specifier = node.arguments[0];
      // A computed module name cannot be checked, so it is not allowed.
      if (!specifier || !ts.isStringLiteralLike(specifier)) specifier = ts.factory.createStringLiteral('<computed>');
    }
    if (specifier) found.push((specifier as ts.StringLiteral).text);
  });
  return found;
}

function resolveLocal(from: string, specifier: string): string | null {
  const base = specifier.startsWith('@/')
    ? path.join(ROOT, specifier.slice(2))
    : path.resolve(path.dirname(from), specifier);
  return [base, `${base}.ts`, `${base}.tsx`, path.join(base, 'index.ts'), path.join(base, 'index.tsx')]
    .find((candidate) => fs.existsSync(candidate) && fs.statSync(candidate).isFile()) ?? null;
}

interface Closure {
  /** Every module reached, with the chain of imports that reached it. */
  modules: Map<string, string>;
  packages: string[];
  unresolved: string[];
}

function follow(seeds: string[]): Closure {
  const modules = new Map<string, string>(seeds.map((file) => [file, relative(file)]));
  const packages: string[] = [];
  const unresolved: string[] = [];
  // A Map iterates over what is added while it is being iterated.
  for (const [file, chain] of modules) {
    for (const specifier of importsOf(file)) {
      if (!specifier.startsWith('@/') && !specifier.startsWith('.')) {
        if (!PACKAGES.includes(specifier)) packages.push(`${specifier}  (${chain})`);
        continue;
      }
      const target = resolveLocal(file, specifier);
      if (!target) unresolved.push(`${specifier}  (${chain})`);
      else if (/\.tsx?$/.test(target) && !modules.has(target)) {
        modules.set(target, `${chain} -> ${relative(target)}`);
      }
    }
  }
  return { modules, packages, unresolved };
}

/** Code that could send something other than a plain GET. */
function writePrimitives(file: string): string[] {
  const found: string[] = [];
  visit(compiled(file), (node) => {
    if ((ts.isPropertyAssignment(node) || ts.isShorthandPropertyAssignment(node))
      && node.name.getText().replace(/['"]/g, '') === 'method') {
      found.push(node.getText());
    }
    if (ts.isIdentifier(node)
      && ['sendBeacon', 'XMLHttpRequest', 'WebSocket', 'EventSource', 'Request'].includes(node.text)) {
      found.push(node.text);
    }
  });
  return found;
}

const seedsByDirectory = TREE.map((directory) => sourcesUnder(path.join(ROOT, directory)));
const closure = follow(seedsByDirectory.flat());
const reached = [...closure.modules.keys()].map(relative);

describe('the check itself', () => {
  it('finds the mobile tree, and follows it out of the tree', () => {
    seedsByDirectory.forEach((files) => expect(files.length).toBeGreaterThan(0));
    expect(reached).toEqual(expect.arrayContaining([
      'app/(mobile)/m/page.tsx', 'components/mobile/MobileApp/index.tsx', PASSKEY, SCAN_JOBS, PUSH, ORDERS,
      // Outside the tree, so reached only by following imports.
      'lib/portfolioTotals.ts', 'lib/configHealth.ts', 'lib/apiBase.ts', 'lib/barrierRace.ts',
    ]));
  });

  it('refuses each store the plan names, and those files exist', () => {
    for (const file of NAMED_STORES) {
      expect(fs.existsSync(path.join(ROOT, file))).toBe(true);
      expect(forbidden(file)).toBe('desktop store');
    }
  });

  it('treats a type-only import as no import', () => {
    // mobileParts takes types from the desktop API client and nothing else.
    const parts = path.join(ROOT, 'lib/mobile/mobileParts.ts');
    expect(fs.readFileSync(parts, 'utf8')).toMatch(/import type [^;]* from '@\/lib\/api'/);
    expect(importsOf(parts)).not.toContain('@/lib/api');
  });

  it('can resolve every import it meets', () => {
    expect(closure.unresolved).toEqual([]);
  });
});

describe('the phone app is read-only', () => {
  it('loads no desktop store, sync, broker, auto-trade or order module, even through a helper', () => {
    const found = [...closure.modules]
      .map(([file, chain]) => [forbidden(relative(file)), chain] as const)
      .filter(([why]) => why !== null)
      .map(([why, chain]) => `${why}: ${chain}`);
    expect(found).toEqual([]);
  });

  it('decides no contract block itself: no module of the phone tree reaches the desktop identity gate or trade card', () => {
    const DESKTOP_GATE = /^(lib\/contractIdentityGate\.ts|components\/organisms\/TradeCard\/)/;
    // Both must exist, or the pattern would refuse nothing.
    for (const file of ['lib/contractIdentityGate.ts', 'components/organisms/TradeCard/index.tsx']) {
      expect(fs.existsSync(path.join(ROOT, file))).toBe(true);
      expect(file).toMatch(DESKTOP_GATE);
    }
    const found = [...closure.modules].filter(([file]) => DESKTOP_GATE.test(relative(file))).map(([, chain]) => chain);
    expect(found).toEqual([]);
  });

  it('loads no other package', () => {
    expect(closure.packages).toEqual([]);
  });

  it('sets a request method nowhere but in the four writer modules', () => {
    const found = [...closure.modules.keys()]
      .filter((file) => !WRITERS.includes(relative(file)))
      .flatMap((file) => writePrimitives(file).map((what) => `${relative(file)}: ${what}`));
    expect(found).toEqual([]);
  });

  it('has a step-up helper for one order that makes no request and keeps nothing', () => {
    const file = path.join(ROOT, PASSKEY);
    let helper: ts.Node | undefined;
    visit(compiled(file), (node) => {
      if (ts.isFunctionDeclaration(node) && node.name?.text === 'getStepUpAssertion') helper = node;
    });
    expect(helper).toBeDefined();
    const used: string[] = [];
    visit(helper as ts.Node, (node) => {
      if (ts.isIdentifier(node)) used.push(node.text);
    });
    // Not the login path (post, postOrRefuse, remember, forget), no request of its own, no storage.
    for (const banned of ['fetch', 'request', 'post', 'postOrRefuse', 'remember', 'forget', 'localStorage', 'sessionStorage']) {
      expect(used).not.toContain(banned);
    }
    expect(used).toEqual(expect.arrayContaining(['authenticator', 'credentialToJson']));
  });

  it('sends the passkey requests to /api/mobile-auth/ only', () => {
    const file = path.join(ROOT, PASSKEY);
    const targets: string[] = [];
    visit(compiled(file), (node) => {
      if (ts.isCallExpression(node) && /(^|\.)fetch$/.test(node.expression.getText())) {
        targets.push(node.arguments[0].getText());
      }
    });
    expect(targets).toEqual(['`${getApiBase()}/api/mobile-auth/${path}`']);
    expect(writePrimitives(file)).toEqual(["method: 'POST'"]);
  });
});

describe('the scan-job writer module', () => {
  const file = path.join(ROOT, SCAN_JOBS);

  it('is reached from the phone tree', () => {
    expect(reached).toContain(SCAN_JOBS);
  });

  it('has one fetch, to /api/scan-jobs under the runtime API address', () => {
    const targets: string[] = [];
    visit(compiled(file), (node) => {
      if (ts.isCallExpression(node) && /(^|.)fetch$/.test(node.expression.getText())) {
        targets.push(node.arguments[0].getText());
      }
    });
    expect(targets).toEqual(['`${getApiBase()}/api/scan-jobs${suffix}`']);
  });

  it('sets POST and nothing else, in one place', () => {
    expect(writePrimitives(file)).toEqual(["method: 'POST'"]);
  });

  it('asks for exactly nine read suffixes, and writes to exactly two of them', () => {
    const reads: string[] = [];
    const writes: string[] = [];
    visit(compiled(file), (node) => {
      if (ts.isCallExpression(node) && node.expression.getText() === 'request') {
        (node.arguments.length > 1 ? writes : reads).push(node.arguments[0].getText());
      }
    });
    // MOBILE-SCHEDULED-RESULTS adds a scheduled run, `/scheduled/${id}`. MOBILE-SCAN-RESULTS-812 adds the
    // PC's manual runs and the three trade cards: GETs only, every one a plain read.
    expect(reads.sort()).toEqual([
      "''", "'/entries'", '`/${id}`', '`/scheduled/${id}`',
      "'/manual'", '`/manual/${mode}`',
      '`/manual/${source.mode}/${source.scanId}/card/${symbol}`',
      '`/${source.jobId}/card/${symbol}`',
      '`/scheduled/${source.runId}/card/${symbol}`',
    ].sort());
    expect(writes.sort()).toEqual(["''", '`/${id}/cancel`'].sort());
  });

  it('sends the entry id and nothing else as a body', () => {
    const bodies: string[] = [];
    visit(compiled(file), (node) => {
      if (ts.isCallExpression(node) && node.expression.getText() === 'request' && node.arguments.length > 1) {
        bodies.push(node.arguments[1].getText());
      }
    });
    expect(bodies.sort()).toEqual(['{ body: { entry_id: entryId } }', '{}'].sort());
  });
});

describe('the push-subscription writer module', () => {
  const file = path.join(ROOT, PUSH);

  it('is reached from the phone tree', () => {
    expect(reached).toContain(PUSH);
  });

  it('has one fetch, to /api/push under the runtime API address', () => {
    const targets: string[] = [];
    visit(compiled(file), (node) => {
      if (ts.isCallExpression(node) && /(^|\.)fetch$/.test(node.expression.getText())) {
        targets.push(node.arguments[0].getText());
      }
    });
    expect(targets).toEqual(['`${getApiBase()}/api/push/${tail}`']);
  });

  it('sets a method in the one fetch only, from the write argument, and passes POST or DELETE to it', () => {
    expect(writePrimitives(file)).toEqual(['method: write.method', "method: 'POST'", "method: 'DELETE'"]);
  });

  it('asks for exactly the public key (GET), and POSTs and DELETEs the subscription', () => {
    const calls: string[] = [];
    visit(compiled(file), (node) => {
      if (ts.isCallExpression(node) && node.expression.getText() === 'request') {
        calls.push(node.arguments.map((a) => a.getText().replace(/\s+/g, ' ')).join(' | '));
      }
    });
    expect(calls.sort()).toEqual([
      "'public-key'",
      "'subscribe' | { method: 'DELETE', body: { endpoint: subscription.endpoint } }",
      "'subscribe' | { method: 'POST', body: { endpoint: json.endpoint, keys: { p256dh: json.keys?.p256dh, auth: json.keys?.auth } }, }",
    ].sort());
  });

});

describe('the phone-order writer module', () => {
  const file = path.join(ROOT, ORDERS);
  const requestCalls = () => {
    const calls: string[][] = [];
    visit(compiled(file), (node) => {
      if (ts.isCallExpression(node) && node.expression.getText() === 'request') {
        calls.push(node.arguments.map((a) => a.getText().replace(/\s+/g, ' ')));
      }
    });
    return calls;
  };

  it('is reached from the phone tree', () => {
    expect(reached).toContain(ORDERS);
  });

  it('has one fetch, to /api/phone-orders under the runtime API address', () => {
    const targets: string[] = [];
    visit(compiled(file), (node) => {
      if (ts.isCallExpression(node) && /(^|\.)fetch$/.test(node.expression.getText())) {
        targets.push(node.arguments[0].getText());
      }
    });
    expect(targets).toEqual(['`${getApiBase()}/api/phone-orders${suffix}`']);
  });

  it('sets POST in one place; the only other `method` is the exit-method name in two bodies', () => {
    expect(writePrimitives(file)).toEqual(["method: 'POST'", 'method: exitMethod', 'method: pick.exitMethod']);
  });

  it('reads the list, one status and the order check, and writes to exactly five paths', () => {
    const calls = requestCalls();
    expect(calls.filter((c) => c.length === 1).map((c) => c[0]).sort()).toEqual([
      "''", '`/${recId}`',
      // The order check (MOBILE-ORDER-BLOCK-REASONS): a GET, no body.
      '`/checks/${ref.origin}/${encodeURIComponent(ref.id)}/${encodeURIComponent(ref.symbol)}`',
    ].sort());
    expect(calls.filter((c) => c.length > 1).map((c) => c[0]).sort()).toEqual([
      "'/confirm'", "'/exit-methods'", "'/preview'", '`/${recId}/cancel`', '`/${recId}/reconcile`',
    ].sort());
  });

  it('sends references and choices only: no price, stop or contract name in any body', () => {
    const bodies = requestCalls().filter((c) => c.length > 1).map((c) => c[1]);
    expect(bodies.sort()).toEqual([
      '{ body: { draft_id: draftId, assertion } }',
      '{ body: { ref: wireRef(ref), contract, method: exitMethod } }',
      '{ body: { ref: wireRef(ref), contract, order_type: orderType, quantity, pick: { result_id: pick.resultId, method: pick.exitMethod, row: pick.row, stop_basis: pick.stopBasis }, confirm_reject: confirmReject, action, }, }',
      '{}', '{}',
    ].sort());
  });
});
