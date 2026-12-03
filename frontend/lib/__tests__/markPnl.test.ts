/** SHORT-STOCK-OPEN-PNL (#768): the one mark-P&L rule the browser recomputes with. */
import { markPnl } from '@/lib/portfolioTotals';

describe('markPnl', () => {
  it('shows a losing short stock as a loss', () => {
    expect(markPnl('XOM|STOCK', 'Bearish', 100, 112, 10)).toEqual({ pnlDollar: -120, pnlPct: -12 });
  });

  it('shows a winning short stock as a gain', () => {
    expect(markPnl('XOM|STOCK', 'Bearish', 100, 91.5, 10)).toEqual({ pnlDollar: 85, pnlPct: 8.5 });
  });

  it('gives a flat short stock a plain zero', () => {
    const flat = markPnl('XOM|STOCK', 'Bearish', 100, 100, 10);
    expect(Object.is(flat.pnlDollar, 0)).toBe(true);
    expect(Object.is(flat.pnlPct, 0)).toBe(true);
  });

  it('leaves a long stock on the long rule', () => {
    expect(markPnl('AAPL|STOCK', 'Bullish', 10, 12, 2)).toEqual({ pnlDollar: 4, pnlPct: 20 });
  });

  it('never flips an option: a Bearish option is a long put', () => {
    expect(markPnl('NVDA|100|2027-01-15|P', 'Bearish', 10, 12, 2)).toEqual({ pnlDollar: 400, pnlPct: 20 });
    expect(markPnl('MSFT|400|2027-01-15|C', 'Bullish', 10, 12, 2)).toEqual({ pnlDollar: 400, pnlPct: 20 });
  });
});
