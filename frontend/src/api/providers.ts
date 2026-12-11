/** Admin provider registry calls (`/api/providers`). Every route is admin-only; the server enforces it. */
import type { QueryClient } from '@tanstack/react-query';
import { apiJson, apiRequest } from './client';
import { settingsKeys } from './settings';

export type ProviderKind = 'llamacpp' | 'openai' | 'anthropic';

/** The flags a model is known to have. Unknown keys (`embedding`) are kept and sent back whole. */
export type ModelCapabilities = Record<string, boolean>;

export interface ProviderModel {
  provider_id: string;
  model_id: string;
  context_window: number | null;
  capabilities: ModelCapabilities | null;
  enabled: boolean;
}

export interface Provider {
  id: string;
  name: string;
  kind: ProviderKind;
  base_url: string;
  enabled: boolean;
  has_key: boolean;
  created_at?: string;
  updated_at?: string;
  models: ProviderModel[];
}

export type TestResult =
  | { ok: true; message: string; model_count: number }
  | { ok: false; message: string; retryable?: boolean };

export type RefreshResult =
  | {
      ok: true;
      /** The ids of the models this refresh stored. */
      added: string[];
      updated: unknown[];
      unchanged: number;
      missing: unknown[];
      skipped: number;
      models: ProviderModel[];
    }
  | { ok: false; message: string; retryable?: boolean };

export interface NewProvider {
  name: string;
  kind: Exclude<ProviderKind, 'llamacpp'>;
  base_url: string;
  enabled: boolean;
}

export interface ProviderChanges {
  name?: string;
  base_url?: string;
  enabled?: boolean;
}

export interface ModelChanges {
  context_window?: number | null;
  capabilities?: ModelCapabilities;
  enabled?: boolean;
}

/**
 * A model id as a path: encoded per segment, `/` kept (the server route takes the rest of the path).
 * An empty, `.` or `..` segment is refused: fetch would fold it onto another route.
 */
export function modelPath(providerId: string, modelId: string): string {
  const segments = modelId.split('/');
  if (segments.some((s) => s === '' || s === '.' || s === '..')) {
    throw new Error('That model id cannot be edited here.');
  }
  return `/api/providers/${encodeURIComponent(providerId)}/models/${segments
    .map(encodeURIComponent)
    .join('/')}`;
}

const providerPath = (id: string) => `/api/providers/${encodeURIComponent(id)}`;

export const providersApi = {
  list: () => apiJson<{ providers: Provider[] }>('/api/providers').then((r) => r.providers),
  create: (body: NewProvider) =>
    apiJson<Provider>('/api/providers', { method: 'POST', json: body }),
  update: (id: string, body: ProviderChanges) =>
    apiJson<Provider>(providerPath(id), { method: 'PATCH', json: body }),
  /** The key travels in this body and nowhere else; the server never returns it. */
  setKey: (id: string, key: string) =>
    apiRequest(`${providerPath(id)}/key`, { method: 'PUT', json: { key } }),
  clearKey: (id: string) => apiRequest(`${providerPath(id)}/key`, { method: 'DELETE' }),
  test: (id: string) => apiJson<TestResult>(`${providerPath(id)}/test`, { method: 'POST' }),
  refresh: (id: string, enableNew: boolean) =>
    apiJson<RefreshResult>(`${providerPath(id)}/refresh`, {
      method: 'POST',
      json: enableNew ? { enable_new: true } : {},
    }),
  updateModel: async (providerId: string, modelId: string, body: ModelChanges) =>
    apiJson<ProviderModel>(modelPath(providerId, modelId), { method: 'PATCH', json: body }),
};

/** A registry change must reach the picker: refresh both the provider list and the model list. */
export function invalidateRegistry(queryClient: QueryClient): Promise<unknown[]> {
  return Promise.all([
    queryClient.invalidateQueries({ queryKey: settingsKeys.providers }),
    queryClient.invalidateQueries({ queryKey: settingsKeys.models }),
  ]);
}
