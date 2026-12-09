import type { ReactNode } from 'react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { onlineManager, QueryClient, QueryClientProvider, useQuery } from '@tanstack/react-query';
import { act, renderHook, waitFor } from '@testing-library/react';
import { settingsKeys } from '../../api/settings';
import {
  REFRESH_FAILED,
  resetProviderWrites,
  useProviderWrite,
  WAIT_MESSAGE,
} from './useProviderWrite';

/** A promise the test settles by hand. */
function deferred<T = void>() {
  let resolve!: (value: T) => void;
  let reject!: (error: unknown) => void;
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

function setup() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const fetches: Array<ReturnType<typeof deferred<unknown[]>>> = [];
  const queryFn = vi.fn(() => {
    const d = deferred<unknown[]>();
    fetches.push(d);
    return d.promise;
  });
  const modelsFn = vi.fn(async () => []);
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={client}>{children}</QueryClientProvider>
  );
  const useHook = () => {
    useQuery({ queryKey: settingsKeys.providers, queryFn });
    useQuery({ queryKey: settingsKeys.models, queryFn: modelsFn });
    return useProviderWrite();
  };
  const view = renderHook(useHook, { wrapper });
  return { client, fetches, queryFn, modelsFn, view, wrapper, useHook };
}

/** Lets the first (mount) fetch finish. */
async function settleMount(ctx: ReturnType<typeof setup>) {
  await waitFor(() => expect(ctx.fetches).toHaveLength(1));
  await act(async () => ctx.fetches[0]!.resolve([]));
}

describe('useProviderWrite', () => {
  afterEach(() => resetProviderWrites());

  it('refuses a second run for the same provider, also in the same tick', async () => {
    const ctx = setup();
    await settleMount(ctx);
    const first = deferred();
    const write = vi.fn(() => first.promise);
    const second = vi.fn(async () => undefined);
    let results: Array<Awaited<ReturnType<typeof ctx.view.result.current.run>>> = [];
    let p1!: Promise<unknown>;
    await act(async () => {
      p1 = ctx.view.result.current.run('p1', write);
      results = [await ctx.view.result.current.run('p1', second)];
    });
    expect(results[0]).toEqual({ ok: false, message: WAIT_MESSAGE });
    expect(second).not.toHaveBeenCalled();
    expect(write).toHaveBeenCalledTimes(1);
    await act(async () => {
      first.resolve();
      await waitFor(() => expect(ctx.fetches).toHaveLength(2));
      ctx.fetches[1]!.resolve([]);
      await p1;
    });
  });

  it('stays busy until the provider list has been read again, not when the write ends', async () => {
    const ctx = setup();
    await settleMount(ctx);
    let done = false;
    let p!: Promise<unknown>;
    await act(async () => {
      p = ctx.view.result.current.run('p1', async () => undefined).then(() => (done = true));
    });
    await waitFor(() => expect(ctx.fetches).toHaveLength(2));
    expect(ctx.view.result.current.isBusy('p1')).toBe(true);
    expect(done).toBe(false);
    await act(async () => {
      ctx.fetches[1]!.resolve([]);
      await p;
    });
    expect(ctx.view.result.current.isBusy('p1')).toBe(false);
  });

  it('a failed write still refetches, clears busy and returns the write message', async () => {
    const ctx = setup();
    await settleMount(ctx);
    let result: unknown;
    await act(async () => {
      const p = ctx.view.result.current.run('p1', async () => {
        throw new Error('That name is taken.');
      });
      await waitFor(() => expect(ctx.fetches).toHaveLength(2));
      ctx.fetches[1]!.resolve([]);
      result = await p;
    });
    expect(result).toEqual({ ok: false, message: 'That name is taken.' });
    expect(ctx.view.result.current.isBusy('p1')).toBe(false);
    expect(ctx.modelsFn).toHaveBeenCalledTimes(2);
  });

  it('a failed refetch keeps the provider busy with Retry, and a good Retry releases it', async () => {
    const ctx = setup();
    await settleMount(ctx);
    let result: unknown;
    await act(async () => {
      const p = ctx.view.result.current.run('p1', async () => undefined);
      await waitFor(() => expect(ctx.fetches).toHaveLength(2));
      ctx.fetches[1]!.reject(new Error('down'));
      result = await p;
    });
    expect(result).toEqual({ ok: false, message: REFRESH_FAILED });
    expect(ctx.view.result.current.isBusy('p1')).toBe(true);
    expect(ctx.view.result.current.needsRetry('p1')).toBe(true);
    // A run is still refused while the list is stale.
    let again: unknown;
    await act(async () => {
      again = await ctx.view.result.current.run('p1', async () => undefined);
    });
    expect(again).toEqual({ ok: false, message: WAIT_MESSAGE });
    const modelsBefore = ctx.modelsFn.mock.calls.length;
    await act(async () => {
      const p = ctx.view.result.current.retry('p1');
      await waitFor(() => expect(ctx.fetches).toHaveLength(3));
      ctx.fetches[2]!.resolve([]);
      result = await p;
    });
    expect(result).toEqual({ ok: true, message: null });
    expect(ctx.view.result.current.isBusy('p1')).toBe(false);
    // Retry runs the same invalidations, the picker's query included.
    expect(ctx.modelsFn.mock.calls.length).toBeGreaterThan(modelsBefore);
  });

  it('the models query is invalidated even when the refetch fails', async () => {
    const ctx = setup();
    await settleMount(ctx);
    await act(async () => {
      const p = ctx.view.result.current.run('p1', async () => undefined);
      await waitFor(() => expect(ctx.fetches).toHaveLength(2));
      ctx.fetches[1]!.reject(new Error('down'));
      await p;
    });
    expect(ctx.modelsFn).toHaveBeenCalledTimes(2);
  });

  it('does not block another provider', async () => {
    const ctx = setup();
    await settleMount(ctx);
    const held = deferred();
    let p1!: Promise<unknown>;
    await act(async () => {
      p1 = ctx.view.result.current.run('p1', () => held.promise);
    });
    const other = vi.fn(async () => undefined);
    let p2!: Promise<unknown>;
    await act(async () => {
      p2 = ctx.view.result.current.run('p2', other);
    });
    expect(other).toHaveBeenCalledTimes(1);
    await act(async () => {
      held.resolve();
      await waitFor(() => expect(ctx.fetches.length).toBeGreaterThanOrEqual(2));
      for (const f of ctx.fetches.slice(1)) f.resolve([]);
      await Promise.all([p1, p2]);
    });
  });

  it('a new hook (a remount of Settings) still sees the provider busy', async () => {
    const ctx = setup();
    await settleMount(ctx);
    const held = deferred();
    let p!: Promise<unknown>;
    await act(async () => {
      p = ctx.view.result.current.run('p1', () => held.promise);
    });
    ctx.view.unmount();
    const fresh = renderHook(ctx.useHook, { wrapper: ctx.wrapper });
    expect(fresh.result.current.isBusy('p1')).toBe(true);
    let refused: unknown;
    await act(async () => {
      refused = await fresh.result.current.run('p1', async () => undefined);
    });
    expect(refused).toEqual({ ok: false, message: WAIT_MESSAGE });
    await act(async () => {
      held.resolve();
      await waitFor(() => expect(ctx.fetches.length).toBeGreaterThanOrEqual(2));
      for (const f of ctx.fetches.slice(1)) f.resolve([]);
      await p;
    });
    expect(fresh.result.current.isBusy('p1')).toBe(false);
  });

  it('a paused (offline) re-read keeps the provider held with Retry instead of releasing it', async () => {
    const ctx = setup();
    await settleMount(ctx);
    onlineManager.setOnline(false);
    try {
      let result: unknown;
      await act(async () => {
        result = await ctx.view.result.current.run('p1', async () => undefined);
      });
      expect(result).toEqual({ ok: false, message: REFRESH_FAILED });
      expect(ctx.view.result.current.needsRetry('p1')).toBe(true);
    } finally {
      onlineManager.setOnline(true);
    }
  });

  it('reads the list again even when nothing observes it (Settings closed mid-write)', async () => {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const queryFn = vi.fn(async () => []);
    await client.fetchQuery({ queryKey: settingsKeys.providers, queryFn });
    const wrapper = ({ children }: { children: ReactNode }) => (
      <QueryClientProvider client={client}>{children}</QueryClientProvider>
    );
    const view = renderHook(() => useProviderWrite(), { wrapper });
    await act(async () => {
      await view.result.current.run('p1', async () => undefined);
    });
    expect(queryFn).toHaveBeenCalledTimes(2);
  });

  it('goes offline during the re-read: a query that never waits for the network ends in Retry, not a hang', async () => {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const queryFn = vi.fn(async () => {
      if (!onlineManager.isOnline()) throw new Error('offline');
      return [];
    });
    const wrapper = ({ children }: { children: ReactNode }) => (
      <QueryClientProvider client={client}>{children}</QueryClientProvider>
    );
    const view = renderHook(
      () => {
        useQuery({ queryKey: settingsKeys.providers, queryFn, networkMode: 'always' });
        return useProviderWrite();
      },
      { wrapper },
    );
    await waitFor(() => expect(queryFn).toHaveBeenCalledTimes(1));
    onlineManager.setOnline(false);
    try {
      let result: unknown;
      await act(async () => {
        result = await view.result.current.run('p1', async () => undefined);
      });
      expect(result).toEqual({ ok: false, message: REFRESH_FAILED });
      expect(view.result.current.needsRetry('p1')).toBe(true);
    } finally {
      onlineManager.setOnline(true);
    }
  });

  it('a read that a newer read of another provider replaces is not reported as a failure', async () => {
    const ctx = setup();
    await settleMount(ctx);
    const w1 = deferred();
    const w2 = deferred();
    let r1!: Promise<unknown>;
    let r2!: Promise<unknown>;
    await act(async () => {
      r1 = ctx.view.result.current.run('p1', () => w1.promise);
      r2 = ctx.view.result.current.run('p2', () => w2.promise);
    });
    await act(async () => {
      w1.resolve();
      await waitFor(() => expect(ctx.fetches).toHaveLength(2));
      w2.resolve();
      await waitFor(() => expect(ctx.fetches).toHaveLength(3));
      for (const f of ctx.fetches.slice(1)) f.resolve([]);
    });
    expect(await r1).toEqual({ ok: true, message: null });
    expect(await r2).toEqual({ ok: true, message: null });
    expect(ctx.view.result.current.needsRetry('p1')).toBe(false);
    expect(ctx.view.result.current.isBusy('p1')).toBe(false);
  });
});
