import type { ReactNode } from 'react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { act, renderHook, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { devicesApi, devicesKeys, type PairingResult } from '../../api/devices';
import { useCreateDevice, useDevices, useRevokeDevice } from './useDevices';

const result: PairingResult = {
  v: 1,
  base_url: 'https://x.example',
  access: { client_id: 'id.access', client_secret: 'sec' },
  device: { id: 'd1', token: 'mai_dev_T' },
  name: 'Pixel',
  link: 'myai://pair?p=x',
};

function setup<T>(hook: () => T) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={client}>{children}</QueryClientProvider>
  );
  return { client, ...renderHook(hook, { wrapper }) };
}

describe('useDevices', () => {
  afterEach(() => vi.restoreAllMocks());

  it('reads the list under the devices key', async () => {
    vi.spyOn(devicesApi, 'list').mockResolvedValue([]);
    const { result: hook, client } = setup(() => useDevices());
    await waitFor(() => expect(hook.current.isSuccess).toBe(true));
    expect(client.getQueryData(devicesKeys.list)).toEqual([]);
  });

  it('revoke refreshes the list even when the server says the device is gone', async () => {
    vi.spyOn(devicesApi, 'revoke').mockRejectedValue(new Error('404'));
    const { result: hook, client } = setup(() => useRevokeDevice());
    const spy = vi.spyOn(client, 'invalidateQueries');
    await act(async () => {
      await hook.current.mutateAsync('d1').catch(() => undefined);
    });
    expect(spy).toHaveBeenCalledWith({ queryKey: devicesKeys.list });
  });
});

describe('useCreateDevice', () => {
  afterEach(() => vi.restoreAllMocks());

  it('refreshes the list without waiting for it, so the result shows at once', async () => {
    vi.spyOn(devicesApi, 'create').mockResolvedValue(result);
    const { result: hook, client } = setup(() => useCreateDevice());
    const spy = vi.spyOn(client, 'invalidateQueries').mockReturnValue(new Promise(() => {}));
    act(() => hook.current.mutate('Pixel'));
    await waitFor(() => expect(hook.current.data).toEqual(result));
    expect(spy).toHaveBeenCalledWith({ queryKey: devicesKeys.list });
  });

  it('reset drops the secret and the idle mutation leaves the cache', async () => {
    vi.spyOn(devicesApi, 'create').mockResolvedValue(result);
    const { result: hook, client } = setup(() => useCreateDevice());
    await act(async () => {
      await hook.current.mutateAsync('Pixel');
    });
    await waitFor(() => expect(hook.current.data).toEqual(result));
    act(() => hook.current.reset());
    await waitFor(() => expect(hook.current.data).toBeUndefined());
    await waitFor(() =>
      expect(
        JSON.stringify(
          client
            .getMutationCache()
            .getAll()
            .map((m) => m.state.data),
        ),
      ).not.toContain('mai_dev_T'),
    );
  });
});
