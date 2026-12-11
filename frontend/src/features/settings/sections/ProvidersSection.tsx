import { useEffect, useRef, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { providersApi } from '../../../api/providers';
import { settingsKeys, SETTINGS_STALE_MS } from '../../../api/settings';
import { SettingsSection } from '../forms';
import { ProviderForm } from '../ProviderForm';
import { ProviderList } from '../ProviderList';
import { ProviderPage } from '../ProviderPage';
import { ProviderTrail } from '../ProviderTrail';
import { useLeaveGuard } from '../useLeaveGuard';
import { useProviderRoute } from '../useProviderRoute';

const NONE: ReadonlySet<string> = new Set();

/**
 * Providers (admin): where models come from. A list that opens a provider's page; the page, New provider
 * and Edit provider open in place of the list (the address says which, so a phone gets each as a screen of
 * its own). The server refuses all of it for anyone but the admin, and this part is never shown to anyone else.
 */
export function ProvidersSection() {
  // `refetchOnMount: 'always'`: reopening Settings must not start from an old list.
  const list = useQuery({
    queryKey: settingsKeys.providers,
    queryFn: providersApi.list,
    staleTime: SETTINGS_STALE_MS,
    refetchOnMount: 'always',
    // A re-read after a write must not wait for the network: a failure shows Try again after the one retry.
    networkMode: 'always',
  });
  const route = useProviderRoute();
  const guard = useLeaveGuard();
  const { phone } = guard;
  const { level } = route;
  const providers = list.data ?? [];
  const found = level.provider ? providers.find((p) => p.id === level.provider) : undefined;
  // An open form keeps the provider it was opened on if a re-read of the list no longer holds it, so a
  // changed form is never taken away without the leave question.
  const lastFound = useRef(found);
  lastFound.current = level.form === 'edit' ? (found ?? lastFound.current) : found;
  const target =
    found ??
    (level.form === 'edit' && guard.dirty && lastFound.current?.id === level.provider
      ? lastFound.current
      : undefined);

  // The models a refresh just brought in carry a New tag until the page is left (another provider, or the list).
  const [newIds, setNewIds] = useState<ReadonlyMap<string, ReadonlySet<string>>>(new Map());
  const shown = useRef(level.provider);
  useEffect(() => {
    if (shown.current !== level.provider) {
      shown.current = level.provider;
      setNewIds(new Map());
    }
  }, [level.provider]);

  // An address that names a provider that is not there (once the list is read) goes back to the list.
  const { up } = route;
  // A changed edit form is kept (above); anything else for a provider that is gone goes back up.
  const missing = level.provider !== null && list.isSuccess && !target;
  useEffect(() => {
    if (missing) up();
  }, [missing, up]);

  // The trail needs the provider it names (the New form names none).
  const trailSteps =
    level.form === 'new'
      ? ['New provider']
      : target
        ? level.form === 'edit'
          ? [target.name, 'Edit provider']
          : [target.name]
        : null;

  let body;
  if (level.form === 'new') {
    body = <ProviderForm key="new" initial={null} onDone={up} />;
  } else if (level.form === 'edit' && target) {
    body = <ProviderForm key={target.id} initial={target} onDone={up} />;
  } else if (level.provider && target) {
    body = (
      <ProviderPage
        key={target.id}
        provider={target}
        newIds={newIds.get(target.id) ?? NONE}
        onAdded={(ids) =>
          setNewIds((prev) =>
            new Map(prev).set(target.id, new Set([...(prev.get(target.id) ?? []), ...ids])),
          )
        }
        onEdit={() => route.openEdit(target.id)}
      />
    );
  } else {
    body = (
      <ProviderList
        providers={providers}
        pending={list.isPending}
        failed={list.isError}
        onRetry={() => void list.refetch()}
        onOpen={(p) => route.open(p.id)}
        onNew={route.openNew}
      />
    );
  }

  // The help line belongs to the list; a provider's page and the forms open without it (as drawn).
  const onList = level.provider === null && level.form === null;

  return (
    <SettingsSection
      id="providers"
      title="Providers"
      leadOnPhone
      lead={onList ? 'Where models come from. A key is sent once and never shown.' : undefined}
    >
      {phone || !trailSteps ? null : <ProviderTrail steps={trailSteps} onUp={up} />}
      {body}
    </SettingsSection>
  );
}
