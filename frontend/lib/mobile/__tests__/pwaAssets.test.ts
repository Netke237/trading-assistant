/** @jest-environment node */
import { execFileSync } from 'child_process';
import { mkdtempSync, readFileSync, readdirSync, rmSync } from 'fs';
import { tmpdir } from 'os';
import { join } from 'path';
import { inflateSync } from 'zlib';

const PUBLIC = join(__dirname, '../../../public');
const SCRIPT = join(__dirname, '../../../scripts/make-mobile-icons.mjs');
const ICONS = ['icon-192.png', 'icon-512.png', 'maskable-192.png', 'maskable-512.png'];

function decode(file: string) {
  const png = readFileSync(file);
  expect(png.subarray(0, 8).toString('hex')).toBe('89504e470d0a1a0a');
  const idat: Buffer[] = [];
  for (let at = 8; at < png.length; at += png.readUInt32BE(at) + 12) {
    if (png.toString('ascii', at + 4, at + 8) === 'IDAT') idat.push(png.subarray(at + 8, at + 8 + png.readUInt32BE(at)));
  }
  return { width: png.readUInt32BE(16), height: png.readUInt32BE(20), pixels: inflateSync(Buffer.concat(idat)) };
}

describe('the web app manifest', () => {
  const manifest = () => JSON.parse(readFileSync(join(PUBLIC, 'm/manifest.webmanifest'), 'utf8'));

  it('installs as a standalone app scoped to /m', () => {
    expect(manifest()).toMatchObject({ start_url: '/m', scope: '/m', display: 'standalone' });
    expect(manifest().name).toBeTruthy();
    expect(manifest().theme_color).toMatch(/^#[0-9a-fA-F]{6}$/);
    expect(manifest().background_color).toMatch(/^#[0-9a-fA-F]{6}$/);
  });

  it('lists 192 and 512 icons, plain and maskable, that exist at their stated size', () => {
    const icons: { src: string; sizes: string; purpose: string }[] = manifest().icons;
    expect(icons.map((i) => `${i.purpose} ${i.sizes}`).sort()).toEqual(
      ['any 192x192', 'any 512x512', 'maskable 192x192', 'maskable 512x512'],
    );
    for (const icon of icons) {
      const { width, height } = decode(join(PUBLIC, icon.src));
      expect(`${width}x${height}`).toBe(icon.sizes);
    }
  });
});

describe('make-mobile-icons.mjs', () => {
  it('is deterministic and produced the committed icons', () => {
    const dirs = [mkdtempSync(join(tmpdir(), 'icons-a-')), mkdtempSync(join(tmpdir(), 'icons-b-'))];
    try {
      for (const dir of dirs) execFileSync(process.execPath, [SCRIPT, dir]);
      expect(readdirSync(dirs[0]).sort()).toEqual(ICONS);
      for (const name of ICONS) {
        expect(readFileSync(join(dirs[0], name)).equals(readFileSync(join(dirs[1], name)))).toBe(true);
        // Pixels, not bytes: another Node build may compress the same image differently.
        expect(decode(join(dirs[0], name)).pixels.equals(decode(join(PUBLIC, 'm/icons', name)).pixels)).toBe(true);
      }
    } finally {
      for (const dir of dirs) rmSync(dir, { recursive: true, force: true });
    }
  });
});
