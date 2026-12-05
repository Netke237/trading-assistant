/*
 * Writes the phone app's icons (MOBILE-P1b B2, #760). No dependencies.
 *   node scripts/make-mobile-icons.mjs [outDir]    (default: public/m/icons)
 */
import { mkdirSync, writeFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { deflateSync } from 'node:zlib';

const outDir = process.argv[2] ?? join(dirname(fileURLToPath(import.meta.url)), '../public/m/icons');

const BACKGROUND = [0x13, 0x17, 0x22];
const UP = [0x26, 0xa6, 0x9a];
const ACCENT = [0x29, 0x62, 0xff];

/* Three rising candles on a 100 x 100 square: [x, y, width, height, colour]. */
const SHAPES = [
  [26, 50, 4, 32, UP], [20, 56, 16, 20, UP],
  [48, 34, 4, 38, ACCENT], [42, 42, 16, 22, ACCENT],
  [70, 18, 4, 40, UP], [64, 24, 16, 24, UP],
];

const CRC = Array.from({ length: 256 }, (_, n) => {
  let c = n;
  for (let k = 0; k < 8; k += 1) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
  return c >>> 0;
});

function chunk(type, data) {
  const body = Buffer.concat([Buffer.from(type, 'ascii'), data]);
  let crc = 0xffffffff;
  for (const byte of body) crc = CRC[(crc ^ byte) & 0xff] ^ (crc >>> 8);
  const out = Buffer.alloc(body.length + 8);
  out.writeUInt32BE(data.length, 0);
  body.copy(out, 4);
  out.writeUInt32BE((crc ^ 0xffffffff) >>> 0, body.length + 4);
  return out;
}

/* `scale` shrinks the artwork around the centre; the background stays full-bleed. */
function png(size, scale) {
  const stride = size * 3 + 1; // one filter byte (0) per row, then RGB
  const raw = Buffer.alloc(stride * size);
  const toArtwork = (pixel) => (((pixel + 0.5) / size) * 100 - 50) / scale + 50;
  for (let y = 0; y < size; y += 1) {
    const v = toArtwork(y);
    for (let x = 0; x < size; x += 1) {
      const u = toArtwork(x);
      const hit = SHAPES.find(([sx, sy, w, h]) => u >= sx && u < sx + w && v >= sy && v < sy + h);
      raw.set(hit ? hit[4] : BACKGROUND, y * stride + 1 + x * 3);
    }
  }
  const header = Buffer.alloc(13);
  header.writeUInt32BE(size, 0);
  header.writeUInt32BE(size, 4);
  header.set([8, 2, 0, 0, 0], 8); // 8-bit RGB, no interlace
  return Buffer.concat([
    Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]),
    chunk('IHDR', header),
    chunk('IDAT', deflateSync(raw, { level: 9 })),
    chunk('IEND', Buffer.alloc(0)),
  ]);
}

mkdirSync(outDir, { recursive: true });
for (const size of [192, 512]) {
  writeFileSync(join(outDir, `icon-${size}.png`), png(size, 1));
  // A maskable icon may be cropped to a circle of 40% radius: keep the artwork inside it.
  writeFileSync(join(outDir, `maskable-${size}.png`), png(size, 0.8));
}
