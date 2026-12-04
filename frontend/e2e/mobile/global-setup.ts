/* A production build for the phone shell check (see playwright.mobile.config.ts). */
import { execFileSync } from 'node:child_process';
import path from 'node:path';

export default function globalSetup() {
  execFileSync(process.execPath, [require.resolve('next/dist/bin/next'), 'build'], {
    cwd: path.resolve(__dirname, '../..'),
    env: { ...process.env, NODE_ENV: 'production' },
    stdio: 'inherit',
  });
}
