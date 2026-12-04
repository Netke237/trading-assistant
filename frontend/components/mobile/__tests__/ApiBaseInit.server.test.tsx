/** @jest-environment node */
import { renderToStaticMarkup } from 'react-dom/server';
import { ApiBaseInit } from '../ApiBaseInit';
import { getApiBase } from '@/lib/apiBase';

it("does not change the server process's own API address when rendered on the server", () => {
  const before = getApiBase();
  const html = renderToStaticMarkup(<ApiBaseInit apiBase="https://api.example"><p>child</p></ApiBaseInit>);
  expect(html).toContain('child');
  expect(getApiBase()).toBe(before);
});
