import { afterEach, describe, expect, it, vi } from 'vitest';
import { ApiError } from './client';
import { devicesApi, type PairingResult } from './devices';
import { must } from '../test/must';

const result: PairingResult = {
  v: 1,
  base_url: 'https://my-ai.example.com',
  access: { client_id: 'abc.access', client_secret: 'cf-secret' },
  device: { id: 'd1', token: 'mai_dev_TOKEN' },
  name: 'Pixel',
  link: 'myai://pair?p=abc',
};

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

  it('creates with POST and the name, and returns the payload without keeping a copy in storage', async () => {
    const fetchMock = respond(201, result);
    vi.stubGlobal('fetch', fetchMock);
    await expect(devicesApi.create('Pixel')).resolves.toEqual(result);
    const [path, init] = must(
      (fetchMock.mock.calls as unknown as [string, RequestInit][])[0],
      'call',
    );
    expect(path).toBe('/api/devices');
    expect(init.method).toBe('POST');
    expect(init.body).toBe(JSON.stringify({ name: 'Pixel' }));
    const stored = JSON.stringify({ ...localStorage }) + JSON.stringify({ ...sessionStorage });
    expect(stored).not.toContain('mai_dev_TOKEN');
    expect(stored).not.toContain('cf-secret');
  });

  it('revokes with DELETE and an encoded id', async () => {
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

  it('keeps the status and code of a not-configured answer', async () => {
    vi.stubGlobal(
      'fetch',
      respond(503, { error: 'Pairing is not set up.', code: 'pairing_not_configured' }),
    );
    const err = await devicesApi.create('Pixel').catch((e: unknown) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect((err as ApiError).status).toBe(503);
    expect((err as ApiError).body).toMatchObject({ code: 'pairing_not_configured' });
    expect((err as ApiError).message).toBe('Pairing is not set up.');
  });
});
