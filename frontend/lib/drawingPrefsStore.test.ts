import { useDrawingPrefsStore } from './drawingPrefsStore';

const KEY = 'bamendjou:drawing-prefs';
const flags = () => {
  const { fibExtraLevels, fibZoneHighlight } = useDrawingPrefsStore.getState();
  return { fibExtraLevels, fibZoneHighlight };
};
const DEFAULTS = { fibExtraLevels: false, fibZoneHighlight: true };

async function loadStored(raw: string) {
  localStorage.setItem(KEY, raw);
  await useDrawingPrefsStore.persist.rehydrate();
}

beforeEach(() => {
  useDrawingPrefsStore.setState(DEFAULTS);
  localStorage.clear();
});

describe('drawingPrefsStore', () => {
  it('defaults to zone highlight on and extra levels off', () => {
    expect(flags()).toEqual(DEFAULTS);
  });

  it('keeps both switches across a reload, under version 1', async () => {
    useDrawingPrefsStore.getState().setFibExtraLevels(true);
    useDrawingPrefsStore.getState().setFibZoneHighlight(false);
    const stored = localStorage.getItem(KEY)!;
    expect(JSON.parse(stored)).toEqual({ state: { fibExtraLevels: true, fibZoneHighlight: false }, version: 1 });

    useDrawingPrefsStore.setState(DEFAULTS);
    await loadStored(stored);
    expect(flags()).toEqual({ fibExtraLevels: true, fibZoneHighlight: false });
  });

  it.each([
    ['garbage', '{not json'],
    ['null', 'null'],
    ['null state', '{"state":null,"version":1}'],
    ['wrong types', '{"state":{"fibExtraLevels":"yes","fibZoneHighlight":0},"version":1}'],
    ['missing fields', '{"state":{},"version":1}'],
    ['null fields from another version', '{"state":{"fibExtraLevels":null,"fibZoneHighlight":null},"version":0}'],
  ])('falls back to the defaults for a %s stored value', async (_name, raw) => {
    await loadStored(raw);
    expect(flags()).toEqual(DEFAULTS);
  });

  it('falls back per field, keeping the readable one', async () => {
    await loadStored('{"state":{"fibExtraLevels":"yes","fibZoneHighlight":false},"version":1}');
    expect(flags()).toEqual({ fibExtraLevels: false, fibZoneHighlight: false });
  });

  it('cleans a value stored under another version', async () => {
    await loadStored('{"state":{"fibExtraLevels":true,"fibZoneHighlight":"x"},"version":0}');
    expect(flags()).toEqual({ fibExtraLevels: true, fibZoneHighlight: true });
  });
});
