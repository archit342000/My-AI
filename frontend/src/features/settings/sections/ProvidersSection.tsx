import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { providersApi } from '../../../api/providers';
import { settingsKeys, SETTINGS_STALE_MS } from '../../../api/settings';
import { Button } from '../../../components/ui/Button';
import { SettingsSection } from '../forms';
import { ProviderForm } from '../ProviderForm';
import { ProviderRow } from '../ProviderRow';

/**
 * Providers (admin): where models come from. Add a provider, set its key (write-only), test it,
 * fetch its models, switch it on or off, and edit what each model can do. The server refuses all of
 * it for anyone but the admin, and this part is never shown to anyone else.
 */
export function ProvidersSection() {
  // `refetchOnMount: 'always'`: reopening Settings must not start from an old list.
  const list = useQuery({
    queryKey: settingsKeys.providers,
    queryFn: providersApi.list,
    staleTime: SETTINGS_STALE_MS,
    refetchOnMount: 'always',
    // A re-read after a write must not wait for the network: a failure shows Retry after the one retry.
    networkMode: 'always',
  });
  const [editing, setEditing] = useState<string | 'new' | null>(null);
  const providers = list.data ?? [];
  const target = editing && editing !== 'new' ? providers.find((p) => p.id === editing) : null;

  return (
    <SettingsSection
      id="providers"
      title="Providers"
      lead="Where models come from. Keys are write-only: they are sent once and never shown."
    >
      <ul className="crud-list">
        {providers.map((provider) => (
          <ProviderRow
            key={provider.id}
            provider={provider}
            onEdit={() => setEditing(provider.id)}
          />
        ))}
      </ul>
      {list.isPending ? (
        <p className="ui-hint crud-none" role="status">
          Loading the providers
        </p>
      ) : list.isError ? (
        <div role="alert" className="crud-none">
          <p className="ui-hint">The providers could not be listed.</p>
          <Button variant="secondary" size="sm" onClick={() => void list.refetch()}>
            Try again
          </Button>
        </div>
      ) : providers.length === 0 ? (
        <p className="ui-hint crud-none">No providers yet.</p>
      ) : null}
      {editing === 'new' || target ? (
        <ProviderForm key={editing} initial={target ?? null} onClose={() => setEditing(null)} />
      ) : (
        <Button variant="quiet" onClick={() => setEditing('new')}>
          New provider
        </Button>
      )}
    </SettingsSection>
  );
}
