/** Signed-in phones (`/api/devices`): list the caller's devices and sign one out. Browser sessions only. */
import { apiJson } from './client';
import type { Nullable } from './types';

/** One signed-in device as the list shows it. Times are epoch milliseconds. Never a token. */
export type SignedInDevice = {
  id: string;
  name: string;
  /** When the phone signed in. */
  created_at: number;
  last_seen_at: Nullable<number>;
  revoked_at: Nullable<number>;
  /** How the device was added: `signin` (email sign-in), or the legacy `pairing` of devices from before it. */
  via: 'pairing' | 'signin';
};

export const devicesKeys = { list: ['devices'] as const };

const enc = encodeURIComponent;

export const devicesApi = {
  list: () => apiJson<SignedInDevice[]>('/api/devices'),
  /** Signs a device out (the server revokes its token). */
  revoke: (id: string) =>
    apiJson<{ success: boolean }>(`/api/devices/${enc(id)}`, { method: 'DELETE' }),
};
