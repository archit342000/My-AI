import { Button, Notice, Row, Rows, Skeleton, StatusLight } from '@archit342000/console-react';
import type { Provider } from '../../api/providers';
import { Icon } from '../../components/icons/Icon';
import { modelsOnSummary, providerKindLabel } from '../../lib/provider-form';

/**
 * The Providers list: a boxed row per provider (its name, its kind and how many models are on, one light
 * with its word) that opens the provider's page, and New provider above it on the right. Nothing else
 * lives in a row.
 */
export function ProviderList({
  providers,
  pending,
  failed,
  onRetry,
  onOpen,
  onNew,
}: {
  providers: Provider[];
  pending: boolean;
  failed: boolean;
  onRetry: () => void;
  onOpen: (provider: Provider) => void;
  onNew: () => void;
}) {
  return (
    <div className="prov-list">
      <div className="prov-list__add">
        <Button variant="secondary" onClick={onNew}>
          <Icon name="plus" size={18} />
          New provider
        </Button>
      </div>
      {pending ? (
        <div className="prov-skeleton" role="status" aria-label="Loading the providers">
          {[0, 1, 2].map((i) => (
            <div key={i} className="prov-skeleton__row">
              <Skeleton width="40%" />
              <Skeleton width="65%" />
            </div>
          ))}
        </div>
      ) : failed && providers.length === 0 ? (
        <Notice tone="bad" actionLabel="Try again" onAction={onRetry}>
          The providers could not be listed.
        </Notice>
      ) : providers.length === 0 ? (
        <p className="ui-hint crud-none">No providers yet.</p>
      ) : (
        <Rows look="boxed" label="Providers">
          {providers.map((provider) => (
            <Row
              key={provider.id}
              start={<Icon name={provider.kind === 'llamacpp' ? 'cpu' : 'cloud'} size={18} />}
              title={provider.name}
              sub={`${providerKindLabel(provider.kind)} · ${modelsOnSummary(provider.models, provider.kind === 'llamacpp')}`}
              end={
                <>
                  <StatusLight
                    label={provider.enabled ? 'On' : 'Off'}
                    tone={provider.enabled ? 'ok' : 'off'}
                  />
                  <Icon name="chevron-right" size={16} />
                </>
              }
              onPress={() => onOpen(provider)}
            />
          ))}
        </Rows>
      )}
    </div>
  );
}
