import type { Provider, ProviderModel } from '../api/providers';

/** A provider as `GET /api/providers` returns it, with the fields a test names overridden. */
export function makeProvider(extra: Partial<Provider> = {}): Provider {
  return {
    id: 'p1',
    name: 'openai',
    kind: 'openai',
    base_url: 'https://api.openai.com/v1',
    enabled: true,
    has_key: true,
    models: [],
    ...extra,
  };
}

export function makeModel(extra: Partial<ProviderModel> = {}): ProviderModel {
  return {
    provider_id: 'p1',
    model_id: 'gpt-4o',
    context_window: 128000,
    capabilities: { vision: true, tools: true, thinking: false },
    enabled: true,
    ...extra,
  };
}
