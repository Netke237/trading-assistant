// Minimal fake of the lightweight-charts v5 surface ChartPane/CandlestickChart use.
// createChart is a jest.fn so tests can inspect the options it was called with
// (mock.calls) and the fake chart instance it returned (mock.results).

const CandlestickSeries = { __brand: 'CandlestickSeries' };
const BarSeries = { __brand: 'BarSeries' };
const LineSeries = { __brand: 'LineSeries' };
const HistogramSeries = { __brand: 'HistogramSeries' };

// priceToCoordinate returns a fixed non-null coordinate while the series is
// live, and null once removed — mirroring the real library (a series with no
// price scale, because it's been detached from every pane, can't resolve a
// coordinate). This is what let a real-browser repro of the volume-profile
// bug prove mainSeries had been silently hijacked to a since-removed
// indicator series: VolumeProfilePrimitive's draw() calls priceToCoordinate
// on whatever series it was attached to, and got null for every bin.
function makeSeriesApi(seriesOptions) {
  const api = {
    __options: seriesOptions,
    __removed: false,
    setData: jest.fn(),
    applyOptions: jest.fn(),
    createPriceLine: jest.fn(),
    priceToCoordinate: jest.fn(() => (api.__removed ? null : 100)),
  };
  return api;
}

// Backed by a live array (not a fixed jest.fn(() => [])) so a test can
// render, add/remove series across a rerender, and then assert on which
// series a given pane *actually* still holds — the mechanism the real
// volume-profile bug hinged on (mainSeries pointing at a series no pane
// holds any more). A static empty-array stub can't distinguish that from
// the correct case.
function makePaneApi(seriesList) {
  let stretchFactor = 1;
  return {
    setHeight: jest.fn(),
    setStretchFactor: jest.fn((v) => { stretchFactor = v; }),
    getStretchFactor: jest.fn(() => stretchFactor),
    getSeries: jest.fn(() => seriesList),
  };
}

// v5 sub-pane API used by IndicatorPanel (chart.addPane() → pane.addSeries()),
// distinct from the plain makePaneApi() above used for chart.panes()[0].
function makeIndicatorPaneApi(index) {
  return {
    setStretchFactor: jest.fn(),
    paneIndex: jest.fn(() => index),
    addSeries: jest.fn((_type, seriesOptions) => makeSeriesApi(seriesOptions)),
  };
}

const createChart = jest.fn((_container, options) => {
  const paneSeriesLists = [[]]; // paneSeriesLists[i] backs panes[i].getSeries()
  const panes = [makePaneApi(paneSeriesLists[0])];
  let nextPaneIndex = 1; // pane 0 is the main chart pane, never created via addPane

  function ensurePane(index) {
    while (paneSeriesLists.length <= index) paneSeriesLists.push([]);
    while (panes.length <= index) panes.push(makePaneApi(paneSeriesLists[panes.length]));
  }

  return {
    __options: options,
    addSeries: jest.fn((_type, seriesOptions, paneIndex = 0) => {
      ensurePane(paneIndex);
      const s = makeSeriesApi(seriesOptions);
      paneSeriesLists[paneIndex].push(s);
      return s;
    }),
    addPane: jest.fn(() => makeIndicatorPaneApi(nextPaneIndex++)),
    removeSeries: jest.fn((s) => {
      // Real lightweight-charts throws if the series was already removed
      // (it looks the series up in an internal map via ensureDefined, which
      // throws once the entry is gone). Match that instead of silently
      // no-op'ing on a double-remove — a mock that tolerates a call pattern
      // the real library would reject can hide a bug that only breaks in
      // the browser while every test using this mock stays green.
      if (s.__removed) throw new Error('removeSeries: series already removed');
      s.__removed = true;
      for (const list of paneSeriesLists) {
        const i = list.indexOf(s);
        if (i !== -1) list.splice(i, 1);
      }
    }),
    removePane: jest.fn((index) => {
      // ChartPane only ever calls removePane on an already-empty pane (it
      // removes each series individually via removeSeries first, in the
      // same effect pass), so paneSeriesLists[index] is normally empty here
      // already. This loop is a defensive invariant for THAT contract, not
      // a simulation of the real library's internals — real
      // lightweight-charts' removePane does not clear a pane's series data
      // the way removeSeries does, so don't extend this mock to model
      // removePane as "destroying" contained series if that's ever relied
      // on; a test that violates ChartPane's empty-pane-only contract
      // should be caught by seeing series unexpectedly marked __removed,
      // not by trusting this mock to match real removePane semantics.
      for (const s of paneSeriesLists[index] ?? []) s.__removed = true;
      paneSeriesLists.splice(index, 1);
      panes.splice(index, 1);
    }),
    panes: jest.fn(() => panes),
    subscribeCrosshairMove: jest.fn(),
    applyOptions: jest.fn(),
    remove: jest.fn(),
    timeScale: jest.fn(() => ({ fitContent: jest.fn() })),
  };
});

// Mirrors lightweight-charts v5's LineType enum values.
const LineType = { Simple: 0, WithSteps: 1, Curved: 2 };

module.exports = { createChart, CandlestickSeries, BarSeries, LineSeries, HistogramSeries, LineType };
