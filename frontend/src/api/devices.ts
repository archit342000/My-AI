/** Paired phones (`/api/devices`): create a pairing, list the caller's devices, revoke one. Browser sessions only. */
import { apiJson } from './client';
import type { Nullable } from './types';

/** One paired device as the list shows it. Times are epoch milliseconds. Never a token. */
export type PairedDevice = {
  id: string;
  name: string;
  created_at: number;
  last_seen_at: Nullable<number>;
  revoked_at: Nullable<number>;
  /** How the device was added: the QR pairing dialog or email sign-in. */
  via: 'pairing' | 'signin';
};

/** The pairing payload, returned once with the `link` the QR code encodes. It holds secrets: never store or log it. */
export type PairingResult = {
  v: number;
  base_url: string;
  access: { client_id: string; client_secret: string };
  device: { id: string; token: string };
  name: string;
  link: string;
};

export const devicesKeys = { list: ['devices'] as const };

const enc = encodeURIComponent;

export const devicesApi = {
  list: () => apiJson<PairedDevice[]>('/api/devices'),
  create: (name: string) =>
    apiJson<PairingResult>('/api/devices', { method: 'POST', json: { name } }),
  revoke: (id: string) =>
    apiJson<{ success: boolean }>(`/api/devices/${enc(id)}`, { method: 'DELETE' }),
};
