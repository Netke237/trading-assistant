/**
 * @jest-environment node
 *
 * One set of order reasons (MOBILE-ORDER-BLOCK-REASONS T2, #976): the server owns the
 * gate codes and their words (backend/app/services/phone_order.py, the gates and
 * ORDER_REASON_FIX), and the phone prints them as sent. This fails if any phone
 * source file carries its own sentence for a gate code: a gate's message or fix
 * line copied from the server, the old NOT_ORDERABLE sentence, or a paraphrase of a
 * gate rule. Only the text the user can read is checked (string literals and JSX
 * text), not comments. The phone's own lines that are not gate reasons stay
 * allowed: the stock-card line, the offline line and the "open the card" fallback.
 */
import * as fs from 'fs';
import * as path from 'path';
import * as ts from 'typescript';

const ROOT = path.resolve(__dirname, '..');
const TREE = ['app/(mobile)', 'components/mobile', 'lib/mobile'];
const GATES = path.resolve(ROOT, '..', 'backend', 'app', 'services', 'phone_order.py');

/** Lines the phone may say itself: none of them is a gate's reason. */
const ALLOWED = [
  'Stock orders are not placed from the phone.',
  'The order check needs a connection.',
  'Order: open the card for the live check',
];

/** Paraphrases of a gate rule, whatever the exact words. */
const PARAPHRASES: RegExp[] = [
  /can(not|'t)? be ordered from the phone/i,
  /only bullish/i,
  /not validated yet/i,
  /earlier trading day/i,
  /puts? cannot/i,
  /new positions a day/i,
  /no stock stop/i,
  /no usable option contract/i,
  /stored no earnings window/i,
  /in market hours|during market hours/i,
];

function sourcesUnder(directory: string): string[] {
  return fs.readdirSync(directory, { withFileTypes: true }).flatMap((entry) => {
    const full = path.join(directory, entry.name);
    if (entry.isDirectory()) return entry.name === '__tests__' ? [] : sourcesUnder(full);
    return /\.tsx?$/.test(entry.name) && !/\.test\.tsx?$/.test(entry.name) ? [full] : [];
  });
}

/** Every piece of text in a file that can reach the screen. */
function texts(file: string): string[] {
  const source = ts.createSourceFile(file, fs.readFileSync(file, 'utf8'), ts.ScriptTarget.Latest, true,
    file.endsWith('.tsx') ? ts.ScriptKind.TSX : ts.ScriptKind.TS);
  const found: string[] = [];
  const visit = (node: ts.Node) => {
    if (ts.isStringLiteral(node) || ts.isNoSubstitutionTemplateLiteral(node)) found.push(node.text);
    else if (ts.isTemplateExpression(node)) {
      found.push(node.head.text, ...node.templateSpans.map((s) => s.literal.text));
    } else if (ts.isJsxText(node) && node.text.trim() !== '') found.push(node.text.trim());
    ts.forEachChild(node, visit);
  };
  visit(source);
  return found;
}

/** The server's own words for every gate code: the refusal messages and the fix lines. */
function serverWords(): string[] {
  const python = fs.readFileSync(GATES, 'utf8');
  const words = new Set<string>();
  for (const m of python.matchAll(/PhoneOrderRefused\(\s*"\w+",\s*((?:f?"[^"]*"\s*)+)/g)) {
    const text = [...m[1].matchAll(/f?"([^"]*)"/g)].map((part) => part[1]).join('');
    if (!text.includes('{')) words.add(text);
    else text.split(/\{[^}]*\}/).filter((piece) => piece.trim().length >= 12).forEach((piece) => words.add(piece.trim()));
  }
  const table = /ORDER_REASON_FIX[^{]*\{([\s\S]*?)\n\}/.exec(python);
  if (table) for (const m of table[1].matchAll(/"\w+":\s*"([^"]+)"/g)) words.add(m[1]);
  return [...words].filter((w) => w.length >= 12);
}

const files = TREE.flatMap((dir) => sourcesUnder(path.join(ROOT, dir)));

describe('the phone has no reason sentence of its own for a gate code', () => {
  const server = serverWords();

  it('reads the server words (so the check below is not empty)', () => {
    expect(server).toEqual(expect.arrayContaining([
      'Bearish setups are not validated yet, so no opening order is placed for them.',
      'Run a new scan so the earnings window is stored.',
    ]));
    expect(server.length).toBeGreaterThan(20);
    expect(files.length).toBeGreaterThan(20);
  });

  it('copies no gate message or fix line, and paraphrases no gate rule', () => {
    const offending: string[] = [];
    for (const file of files) {
      for (const text of texts(file)) {
        if (ALLOWED.includes(text.trim())) continue;
        const copied = server.find((words) => text.includes(words));
        const paraphrase = PARAPHRASES.find((pattern) => pattern.test(text));
        if (copied || paraphrase) offending.push(`${path.relative(ROOT, file)}: ${JSON.stringify(text)}`);
      }
    }
    expect(offending).toEqual([]);
  });

  it('would catch the old NOT_ORDERABLE sentence', () => {
    const old = 'Only bullish call options can be ordered from the phone.';
    expect(PARAPHRASES.some((pattern) => pattern.test(old))).toBe(true);
  });

  it('keeps the phone lines that are not gate reasons allowed', () => {
    for (const line of ALLOWED) {
      expect(PARAPHRASES.some((pattern) => pattern.test(line))).toBe(false);
      expect(server.some((words) => line.includes(words))).toBe(false);
    }
  });
});
