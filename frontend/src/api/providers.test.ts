import { QueryClient } from '@tanstack/react-query';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { invalidateRegistry, modelPath, providersApi } from './providers';
import { settingsKeys, type LoadedModel } from './settings';

function stubFetch(body: unknown = {}) {
  const fetchMock = vi.fn<typeof fetch>(
    async () =>
      new Response(JSON.stringify(body), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      }),
  );
  vi.stubGlobal('fetch', fetchMock);
  return fetchMock;
}
const sent = (fetchMock: ReturnType<typeof stubFetch>) => {
  const call = fetchMock.mock.calls[0];
  const raw = call?.[1]?.body;
  return {
    path: call?.[0],
    method: call?.[1]?.method,
    body: raw === undefined || raw === null ? undefined : (JSON.parse(String(raw)) as unknown),
  };
};

describe('provider calls', () => {
  afterEach(() => vi.unstubAllGlobals());

  it('list unwraps providers', async () => {
    const fetchMock = stubFetch({ providers: [{ id: 'p1' }] });
    expect(await providersApi.list()).toEqual([{ id: 'p1' }]);
    expect(sent(fetchMock)).toMatchObject({ path: '/api/providers' });
  });

  it('create posts the four fields and no key', async () => {
    const fetchMock = stubFetch({});
    await providersApi.create({
      name: 'openai',
      kind: 'openai',
      base_url: 'https://api.openai.com/v1',
      enabled: true,
    });
    expect(sent(fetchMock)).toEqual({
      path: '/api/providers',
      method: 'POST',
      body: {
        name: 'openai',
        kind: 'openai',
        base_url: 'https://api.openai.com/v1',
        enabled: true,
      },
    });
  });

  it('update patches only what it is given', async () => {
    const fetchMock = stubFetch({});
    await providersApi.update('p 1', { enabled: false });
    expect(sent(fetchMock)).toEqual({
      path: '/api/providers/p%201',
      method: 'PATCH',
      body: { enabled: false },
    });
  });

  it('the key appears only in the PUT key body', async () => {
    const fetchMock = stubFetch({});
    await providersApi.setKey('p1', 'sk-secret');
    expect(sent(fetchMock)).toEqual({
      path: '/api/providers/p1/key',
      method: 'PUT',
      body: { key: 'sk-secret' },
    });
    expect(String(fetchMock.mock.calls[0]?.[0])).not.toContain('sk-secret');
  });

  it('clearKey deletes the key', async () => {
    const fetchMock = stubFetch({});
    await providersApi.clearKey('p1');
    expect(sent(fetchMock)).toEqual({
      path: '/api/providers/p1/key',
      method: 'DELETE',
      body: undefined,
    });
  });

  it('test posts with no body', async () => {
    const fetchMock = stubFetch({ ok: true, message: 'x', model_count: 2 });
    await providersApi.test('p1');
    expect(sent(fetchMock)).toEqual({
      path: '/api/providers/p1/test',
      method: 'POST',
      body: undefined,
    });
  });

  it('refresh sends enable_new only when asked', async () => {
    let fetchMock = stubFetch({});
    await providersApi.refresh('p1', false);
    expect(sent(fetchMock).body).toEqual({});
    fetchMock = stubFetch({});
    await providersApi.refresh('p1', true);
    expect(sent(fetchMock)).toEqual({
      path: '/api/providers/p1/refresh',
      method: 'POST',
      body: { enable_new: true },
    });
  });

  it('updateModel sends an explicit null window and encodes per segment', async () => {
    const fetchMock = stubFetch({});
    await providersApi.updateModel('p1', 'openai/gpt-4o mini', { context_window: null });
    expect(sent(fetchMock)).toEqual({
      path: '/api/providers/p1/models/openai/gpt-4o%20mini',
      method: 'PATCH',
      body: { context_window: null },
    });
  });
});

describe('modelPath', () => {
  it('keeps slashes and encodes each segment', () => {
    expect(modelPath('p1', 'openai/gpt-4o')).toBe('/api/providers/p1/models/openai/gpt-4o');
    expect(modelPath('p1', 'a b')).toBe('/api/providers/p1/models/a%20b');
  });

  it.each(['', 'a//b', '.', '..', 'a/../b', '/a', 'a/'])('refuses %j', async (id) => {
    expect(() => modelPath('p1', id)).toThrow();
    const fetchMock = stubFetch({});
    await expect(providersApi.updateModel('p1', id, { enabled: true })).rejects.toThrow();
    expect(fetchMock).not.toHaveBeenCalled();
  });
});

describe('invalidateRegistry', () => {
  it('invalidates the providers and the models', async () => {
    const client = new QueryClient();
    const spy = vi.spyOn(client, 'invalidateQueries');
    await invalidateRegistry(client);
    const keys = spy.mock.calls.map((c) => c[0]?.queryKey);
    expect(keys).toContainEqual(settingsKeys.providers);
    expect(keys).toContainEqual(settingsKeys.models);
  });
});

describe('contract shape', () => {
  it('a contract-shaped entry type-checks against LoadedModel', () => {
    const entry: LoadedModel = {
      id: 'openai/gpt-4o',
      object: 'model',
      provider: { id: 'p1', name: 'openai', kind: 'openai' },
      model: 'gpt-4o',
      context_window: 128000,
      capabilities: { vision: true, tools: true, thinking: false },
      status: { value: 'available' },
    };
    expect(entry.provider?.kind).toBe('openai');
  });
});
