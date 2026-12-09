import { afterEach, describe, expect, it, vi } from 'vitest';
import { devicesApi } from './devices';
import { must } from '../test/must';

function respond(status: number, body: unknown) {
  return vi.fn(
    async () =>
      new Response(JSON.stringify(body), {
        status,
        headers: { 'Content-Type': 'application/json' },
      }),
  );
}

describe('devicesApi', () => {
  afterEach(() => {
    vi.unstubAllGlobals();
    localStorage.clear();
    sessionStorage.clear();
  });

  it('lists devices from GET /api/devices', async () => {
    const fetchMock = respond(200, [{ id: 'd1', name: 'Pixel' }]);
    vi.stubGlobal('fetch', fetchMock);
    await expect(devicesApi.list()).resolves.toEqual([{ id: 'd1', name: 'Pixel' }]);
    expect((fetchMock.mock.calls as unknown[][])[0]?.[0]).toBe('/api/devices');
  });

  it('signs out with DELETE and an encoded id', async () => {
    const fetchMock = respond(200, { success: true });
    vi.stubGlobal('fetch', fetchMock);
    await devicesApi.revoke('a/b c');
    const [path, init] = must(
      (fetchMock.mock.calls as unknown as [string, RequestInit][])[0],
      'call',
    );
    expect(path).toBe('/api/devices/a%2Fb%20c');
    expect(init.method).toBe('DELETE');
  });
});
