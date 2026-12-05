import { PARTS } from '@/lib/mobile/mobileParts';
import {
  SNAPSHOT_KEY, SNAPSHOT_STORE, deleteSnapshot, readSnapshot, snapshotGeneration, writeSnapshotPart,
} from '@/lib/mobile/snapshot';
import { clearSnapshot } from '@/lib/mobile/snapshotClear';
import { installFakeIndexedDB } from '../../../__mocks__/fakeIndexedDB';
import { wire } from '../../../__mocks__/mobileDataFakes';

let db: ReturnType<typeof installFakeIndexedDB>;
const positions = PARTS.positions.parse(wire.positions);
const regime = PARTS.regime.parse(wire.regime);
const T = Date.now() - 60_000;

beforeEach(() => { db = installFakeIndexedDB(); });
afterEach(() => { db.uninstall(); });

const good = () => ({ version: 1, parts: { positions: { data: positions, asOf: T } } });

it('keeps one record under bamendjou:mobile-snapshot, with a time per part and none for the record', async () => {
  await writeSnapshotPart('positions', positions, T, snapshotGeneration());
  await writeSnapshotPart('regime', regime, T + 5, snapshotGeneration());
  expect(SNAPSHOT_KEY).toBe('bamendjou:mobile-snapshot');
  expect(db.peek(SNAPSHOT_KEY)).toEqual({
    version: 1,
    parts: { positions: { data: positions, asOf: T }, regime: { data: regime, asOf: T + 5 } },
  });
  expect(await readSnapshot()).toEqual(db.peek(SNAPSHOT_KEY));
});

it('does not lose a part when several are written at once', async () => {
  const generation = snapshotGeneration();
  await Promise.all([
    writeSnapshotPart('positions', positions, T, generation),
    writeSnapshotPart('regime', regime, T, generation),
    writeSnapshotPart('watchlist', PARTS.watchlist.parse(wire.watchlist), T, generation),
    writeSnapshotPart('alerts', PARTS.alerts.parse(wire.alerts), T, generation),
  ]);
  expect(Object.keys((await readSnapshot())!.parts).sort())
    .toEqual(['alerts', 'positions', 'regime', 'watchlist']);
});

it('never replaces a part with an older one', async () => {
  await writeSnapshotPart('positions', positions, T, snapshotGeneration());
  await writeSnapshotPart('positions', [], T - 1_000, snapshotGeneration());
  expect((await readSnapshot())!.parts.positions).toEqual({ data: positions, asOf: T });
});

it.each([
  ['an unknown version', { version: 2, parts: {} }],
  ['no version', { parts: {} }],
  ['a string', 'snapshot'],
  ['an array', []],
  ['no parts', { version: 1 }],
  ['a record-level time only', { version: 1, asOf: T }],
  ['an unknown part', { version: 1, parts: { ...good().parts, risk: { data: {}, asOf: T } } }],
  ['a part without a time', { version: 1, parts: { positions: { data: positions } } }],
  ['a part with a text time', { version: 1, parts: { positions: { data: positions, asOf: '1' } } }],
  ['one malformed part beside a good one', {
    version: 1, parts: { ...good().parts, regime: { data: { overall: 'GREAT' }, asOf: T } },
  }],
  ['one malformed row', {
    version: 1, parts: { positions: { data: [...(positions as unknown[]), { symbol: 'X' }], asOf: T } },
  }],
])('reads %s as none', async (_name, record) => {
  db.seed(SNAPSHOT_STORE, SNAPSHOT_KEY, record);
  expect(await readSnapshot()).toBeNull();
});

it('replaces a malformed record on the next write', async () => {
  db.seed(SNAPSHOT_STORE, SNAPSHOT_KEY, { version: 9, parts: { positions: 'junk' } });
  await writeSnapshotPart('regime', regime, T, snapshotGeneration());
  expect(db.peek(SNAPSHOT_KEY)).toEqual({ version: 1, parts: { regime: { data: regime, asOf: T } } });
});

it('ignores a part dated in the future', async () => {
  db.seed(SNAPSHOT_STORE, SNAPSHOT_KEY, {
    version: 1,
    parts: { positions: { data: positions, asOf: Date.now() + 3_600_000 }, regime: { data: regime, asOf: T } },
  });
  expect(Object.keys((await readSnapshot())!.parts)).toEqual(['regime']);
});

it('is gone after "clear", and a write that started before it does nothing', async () => {
  await writeSnapshotPart('positions', positions, T, snapshotGeneration());
  const before = snapshotGeneration();
  const late = writeSnapshotPart('regime', regime, T, before);
  await clearSnapshot();
  await late;
  await writeSnapshotPart('regime', regime, T, before);
  expect(db.peek(SNAPSHOT_KEY)).toBeUndefined();
  expect(await readSnapshot()).toBeNull();
});

it('is cleared by the handler it registers when it is imported', async () => {
  await writeSnapshotPart('positions', positions, T, snapshotGeneration());
  await clearSnapshot();
  expect(db.peek(SNAPSHOT_KEY)).toBeUndefined();
});

describe('without a working IndexedDB', () => {
  const uses = async () => {
    await expect(writeSnapshotPart('positions', positions, T, snapshotGeneration())).resolves.toBeUndefined();
    await expect(readSnapshot()).resolves.toBeNull();
  };

  it('does nothing when there is none', async () => {
    db.uninstall();
    await uses();
    await expect(deleteSnapshot()).resolves.toBeUndefined();
  });

  it('does nothing when it cannot be opened', async () => {
    db.mode.openFails = true;
    await uses();
  });

  it('does nothing when a write throws', async () => {
    db.mode.putThrows = true;
    await uses();
  });
});
