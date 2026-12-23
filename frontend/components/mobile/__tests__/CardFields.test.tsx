import { readFileSync } from 'fs';
import { join } from 'path';
import { render, screen } from '@testing-library/react';
import '@testing-library/jest-dom';
import { Field } from '../ScanJobs/CardFields';

// PHONE-BLOCKED-LABEL: on a 375 px phone the long "Blocked" sentence squeezed its
// label to a letter or two per line. Presentation only: the label keeps its own
// width on one line and the value wraps beside it. jsdom does no layout, so the
// test pins the classes on the row and the CSS rules behind them.
//
// Echo CSS-module keys so the classes are observable.
jest.mock('../ScanJobs/ScanJobs.module.css', () =>
  new Proxy({}, { get: (_t, k) => (k === '__esModule' ? false : k) }));

const css = readFileSync(join(__dirname, '..', 'ScanJobs', 'ScanJobs.module.css'), 'utf8');
const rule = (selector: string) => {
  const at = css.indexOf(`${selector} {`);
  return at < 0 ? '' : css.slice(at, css.indexOf('}', at));
};

const SENTENCE = "This contract's expiry did not match its other saved details, so it cannot be quoted, tracked or ordered. Run a new scan.";

describe('a card field row', () => {
  it('marks the label as the part that keeps its width and the value as the part that wraps', () => {
    render(<Field label="Blocked" value={SENTENCE} />);
    const label = screen.getByText('Blocked');
    expect(label).toHaveClass('fieldLabel');
    expect(label.nextElementSibling).toHaveClass('value');
    expect(label.nextElementSibling?.textContent).toBe(SENTENCE);
  });

  it('keeps the label on one line at its own width', () => {
    expect(rule('.fieldLabel')).toMatch(/flex-shrink:\s*0;/);
    expect(rule('.fieldLabel')).toMatch(/white-space:\s*nowrap;/);
  });

  it('lets a long value shrink and wrap, even inside a long word', () => {
    expect(rule('.value')).toMatch(/min-width:\s*0;/);
    expect(rule('.value')).toMatch(/overflow-wrap:\s*anywhere;/);
  });

  // Regression guard: these rules predate the fix and must survive it.
  it('keeps a short value on the right, as before', () => {
    expect(rule('.field')).toMatch(/justify-content:\s*space-between;/);
    expect(rule('.value')).toMatch(/text-align:\s*right;/);
  });
});
