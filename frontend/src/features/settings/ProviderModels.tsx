import { useIsFetching, useQueryClient } from '@tanstack/react-query';
import {
  providersApi,
  type ModelChanges,
  type Provider,
  type ProviderModel,
} from '../../api/providers';
import { settingsKeys } from '../../api/settings';
import { trackSave } from '../../lib/save-light';
import { ProviderModelRow } from './ProviderModelRow';
import { useProviderWrite, type WriteResult } from './useProviderWrite';

/**
 * The models of one provider, disabled ones included (the aggregate model list hides them). Every
 * change goes through the provider's write guard; the controls stay off while the provider is busy
 * and while the provider list is being read.
 */
export function ProviderModels({ provider }: { provider: Provider }) {
  const queryClient = useQueryClient();
  const writer = useProviderWrite();
  const fetching = useIsFetching({ queryKey: settingsKeys.providers }) > 0;
  const disabled = writer.isBusy(provider.id) || fetching;

  async function save(
    modelId: string,
    make: (stored: ProviderModel) => ModelChanges | null,
  ): Promise<WriteResult | null> {
    // The stored model is read from the cache now, not from a copy made when this was drawn.
    const stored = queryClient
      .getQueryData<Provider[]>(settingsKeys.providers)
      ?.find((p) => p.id === provider.id)
      ?.models.find((m) => m.model_id === modelId);
    if (!stored) return { ok: false, message: 'This model is no longer listed. Refresh the list.' };
    const changes = make(stored);
    if (!changes) return null;
    return writer.run(provider.id, () =>
      trackSave(providersApi.updateModel(provider.id, modelId, changes)),
    );
  }

  if (provider.models.length === 0) {
    return (
      <p className="ui-hint prov-models__none">No models yet. Refresh the list to fetch them.</p>
    );
  }
  return (
    <ul className="prov-models" aria-label={`Models of ${provider.name}`}>
      {provider.models.map((model) => (
        <ProviderModelRow key={model.model_id} model={model} disabled={disabled} onSave={save} />
      ))}
    </ul>
  );
}
