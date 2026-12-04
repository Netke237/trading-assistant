import { Children, isValidElement, type ReactElement, type ReactNode } from 'react';
import MobileLayout, { dynamic, metadata, viewport } from '../../../app/(mobile)/m/layout';
import { ApiBaseInit } from '../ApiBaseInit';
import { MobileThemeSync } from '../MobileThemeSync';

type El = ReactElement<{ apiBase?: string | null; children?: ReactNode }>;

function parts(): El[] {
  const root = MobileLayout({ children: 'page' }) as El;
  return Children.toArray(root.props.children).filter(isValidElement) as El[];
}

describe('the /m layout', () => {
  const saved = process.env.MOBILE_API_BASE_URL;
  afterEach(() => {
    if (saved === undefined) delete process.env.MOBILE_API_BASE_URL;
    else process.env.MOBILE_API_BASE_URL = saved;
  });

  it('is rendered per request', () => {
    expect(dynamic).toBe('force-dynamic');
  });

  it('reads MOBILE_API_BASE_URL at render time, not at import time', () => {
    process.env.MOBILE_API_BASE_URL = 'https://api.example';
    const init = parts().find((p) => p.type === ApiBaseInit)!;
    expect(init.props.apiBase).toBe('https://api.example');
    expect(init.props.children).toBe('page');
    delete process.env.MOBILE_API_BASE_URL;
    expect(parts().find((p) => p.type === ApiBaseInit)!.props.apiBase).toBeNull();
  });

  it('follows the system theme even when no address is configured', () => {
    expect(parts().some((p) => p.type === MobileThemeSync)).toBe(true);
  });

  it('declares the manifest, the viewport and the install meta tags', () => {
    expect(metadata.manifest).toBe('/m/manifest.webmanifest');
    expect(metadata.appleWebApp).toMatchObject({ capable: true });
    expect(viewport).toMatchObject({ width: 'device-width', initialScale: 1 });
  });
});
