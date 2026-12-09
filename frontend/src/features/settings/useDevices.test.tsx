import type { ReactNode } from 'react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { act, renderHook, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { devicesApi, devicesKeys } from '../../api/devices';
import { useDevices, useRevokeDevice } from './useDevices';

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

  it('sign-out refreshes the list even when the server says the device is gone', async () => {
    vi.spyOn(devicesApi, 'revoke').mockRejectedValue(new Error('404'));
    const { result: hook, client } = setup(() => useRevokeDevice());
    const spy = vi.spyOn(client, 'invalidateQueries');
    await act(async () => {
      await hook.current.mutateAsync('d1').catch(() => undefined);
    });
    expect(spy).toHaveBeenCalledWith({ queryKey: devicesKeys.list });
  });
});
