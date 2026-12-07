import { useCallback, useSyncExternalStore } from 'react';
import { useQueryClient, type QueryClient } from '@tanstack/react-query';
import { settingsKeys } from '../../api/settings';
import { errorMessage } from '../../lib/provider-form';

/**
 * The one write guard for everything under a provider (its enable switch, refresh, key calls, edit and
 * every control of its models). A write starts only when the provider is idle; the provider then stays
 * busy until the provider list has been read again, so the next click always starts from what the
 * server holds now. The busy state is module-level, so a remount of Settings during a write sees it.
 */

export const WAIT_MESSAGE = 'Wait for the current change to finish.';
export const REFRESH_FAILED = 'The list could not be refreshed.';

/** `writing`: a write or its refetch is running. `stale`: the refetch failed; Retry is offered. */
type Phase = 'writing' | 'stale';

let phases: ReadonlyMap<string, Phase> = new Map();
const listeners = new Set<() => void>();

function setPhase(id: string, phase: Phase | null): void {
  const next = new Map(phases);
  if (phase) next.set(id, phase);
  else next.delete(id);
  phases = next;
  for (const listener of listeners) listener();
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

/** Clears every busy provider (tests only: the state outlives a component on purpose). */
export function resetProviderWrites(): void {
  phases = new Map();
  for (const listener of listeners) listener();
}

export interface WriteResult {
  ok: boolean;
  /** The write's own error, else the refetch error; null when everything went through. */
  message: string | null;
}

/** Reads the provider list again (throws when that fails) and tells the picker's query to refresh. */
async function refetch(queryClient: QueryClient): Promise<void> {
  void queryClient.invalidateQueries({ queryKey: settingsKeys.models });
  // `all`: the re-read must also happen when Settings was closed mid-write and nothing observes the list.
  await queryClient.invalidateQueries(
    { queryKey: settingsKeys.providers, refetchType: 'all' },
    { throwOnError: true },
  );
  // A paused re-read (a retry waiting while the window is not in focus) makes invalidateQueries resolve at once: the list is still the old one.
  if (queryClient.getQueryState(settingsKeys.providers)?.fetchStatus === 'paused') {
    throw new Error('The list re-read is paused.');
  }
}

export interface ProviderWriter {
  /** Runs `write` for the provider when it is idle; never rejects. */
  run: (providerId: string, write: () => Promise<unknown>) => Promise<WriteResult>;
  /** After a failed refetch: reads the list again; the provider is released when that works. */
  retry: (providerId: string) => Promise<WriteResult>;
  /** True while a write or its refetch runs, or until Retry has worked. */
  isBusy: (providerId: string) => boolean;
  /** True when the refetch failed and the provider waits for Retry. */
  needsRetry: (providerId: string) => boolean;
}

export function useProviderWrite(): ProviderWriter {
  const queryClient = useQueryClient();
  const current = useSyncExternalStore(subscribe, () => phases);

  const settle = useCallback(
    async (providerId: string, writeMessage: string | null): Promise<WriteResult> => {
      try {
        await refetch(queryClient);
      } catch {
        setPhase(providerId, 'stale');
        return { ok: false, message: writeMessage ?? REFRESH_FAILED };
      }
      setPhase(providerId, null);
      return { ok: writeMessage === null, message: writeMessage };
    },
    [queryClient],
  );

  const run = useCallback(
    async (providerId: string, write: () => Promise<unknown>): Promise<WriteResult> => {
      // Read the module state, not a render's copy: two calls in one tick must see each other.
      if (phases.has(providerId)) return { ok: false, message: WAIT_MESSAGE };
      setPhase(providerId, 'writing');
      let writeMessage: string | null = null;
      try {
        await write();
      } catch (error) {
        writeMessage = errorMessage(error, 'The change could not be saved. Try again.');
      }
      return settle(providerId, writeMessage);
    },
    [settle],
  );

  const retry = useCallback(
    async (providerId: string): Promise<WriteResult> => {
      if (phases.get(providerId) !== 'stale') return { ok: false, message: WAIT_MESSAGE };
      setPhase(providerId, 'writing');
      return settle(providerId, null);
    },
    [settle],
  );

  return {
    run,
    retry,
    isBusy: (providerId) => current.has(providerId),
    needsRetry: (providerId) => current.get(providerId) === 'stale',
  };
}
