import { useEffect, useRef, useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { modelsApi, settingsKeys, SETTINGS_STALE_MS } from '../../../api/settings';
import {
  Button,
  HoldScreen,
  Notice,
  PHONE_QUERY,
  Row,
  Rows,
  SearchBox,
  showToast,
  StatusLight,
  useMediaQuery,
} from '@archit342000/console-react';
import { Icon } from '../../../components/icons/Icon';
import { groupModels, isLlamaCppModel, modelDetail } from '../../../lib/model-options';
import { SettingsSection, SubHead } from '../forms';
import { SpeedTestScreen } from '../SpeedTestScreen';
import { useOpenSettings } from '../settings-nav';

/** How often the list is read: slowly at rest, quickly while a model is being loaded. */
const POLL_MS = 5000;
const POLL_LOADING_MS = 1500;
/** The longest the whole-screen wait stays up. A load that takes longer carries on behind the page. */
const HOLD_MAX_MS = 180_000;

/**
 * Models (admin): what is loaded, load and unload, and the speed test. Loading a model makes the
 * server free memory first, so the whole screen waits until the model is ready.
 */
export function ModelsSection() {
  const queryClient = useQueryClient();
  const phone = useMediaQuery(PHONE_QUERY);
  const openSettings = useOpenSettings();
  const [loadingId, setLoadingId] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [query, setQuery] = useState('');
  const [speedOpen, setSpeedOpen] = useState(false);
  const searchRow = useRef<HTMLDivElement>(null);
  const models = useQuery({
    queryKey: settingsKeys.models,
    queryFn: modelsApi.list,
    staleTime: SETTINGS_STALE_MS,
    refetchInterval: loadingId ? POLL_LOADING_MS : POLL_MS,
  });
  const refresh = () => queryClient.invalidateQueries({ queryKey: settingsKeys.models });
  // The server's own order: a provider's group stays where the listing puts it (each group sorts its models).
  const all = models.data ?? [];
  const needle = query.trim().toLowerCase();
  const shown = all.filter(
    (m) => m.id.toLowerCase().includes(needle) || m.provider?.name.toLowerCase().includes(needle),
  );

  // The wait ends when the model reports loaded, or after the longest time it may take.
  const held = all.find((m) => m.id === loadingId);
  const heldLoaded = held?.status?.value === 'loaded';
  const started = useRef(0);
  useEffect(() => {
    if (!loadingId) return undefined;
    if (heldLoaded) {
      setLoadingId(null);
      showToast(`${loadingId} is ready`, 'success');
      return undefined;
    }
    const left = Math.max(0, HOLD_MAX_MS - (Date.now() - started.current));
    const timer = window.setTimeout(() => {
      setLoadingId(null);
      showToast(`${loadingId} is still loading. It will show as loaded when it is ready.`, 'info');
    }, left);
    return () => window.clearTimeout(timer);
  }, [loadingId, heldLoaded]);

  async function load(id: string) {
    started.current = Date.now();
    setLoadingId(id);
    try {
      await modelsApi.load(id);
      await refresh();
    } catch (err) {
      setLoadingId(null);
      showToast(
        err instanceof Error ? err.message : `${id} could not be loaded. Try again.`,
        'error',
      );
    }
  }

  async function unload(id: string) {
    setBusyId(id);
    try {
      await modelsApi.unload(id);
      await refresh();
    } catch (err) {
      showToast(
        err instanceof Error ? err.message : `${id} could not be unloaded. Try again.`,
        'error',
      );
    } finally {
      setBusyId(null);
    }
  }

  return (
    <SettingsSection id="models" title="Models">
      <div ref={searchRow} className="model-search">
        <SearchBox
          className="model-search__box"
          value={query}
          onChange={setQuery}
          label="Search models or providers"
          placeholder="Search models or providers"
          clearLabel="Clear the search"
        />
        <Button
          variant="secondary"
          aria-expanded={speedOpen}
          aria-controls="model-speed-test"
          onClick={() => setSpeedOpen((open) => !open)}
        >
          <Icon name="zap" size={18} />
          Speed test
        </Button>
      </div>
      {/* Kept mounted when closed: unmounting would stop a test that is running. */}
      <SpeedTestScreen
        id="model-speed-test"
        models={(models.data ?? []).filter(isLlamaCppModel)}
        open={speedOpen}
        onClose={() => setSpeedOpen(false)}
        returnTo={searchRow}
      />
      {models.isPending ? (
        <p className="ui-hint crud-none" role="status">
          Loading the models
        </p>
      ) : null}
      {models.isError ? (
        <Notice tone="bad" actionLabel="Try again" onAction={() => void models.refetch()}>
          The models could not be listed. Check that the model server is running.
        </Notice>
      ) : null}
      {groupModels(shown).map((group) => (
        <div key={group.name} className="model-group">
          <SubHead
            rule={false}
            end={group.local ? 'On this server · one loaded at a time' : undefined}
          >
            {group.name}
          </SubHead>
          <Rows look="boxed" label={`Models of ${group.name}`}>
            {group.models.map((m) => {
              const status = m.status?.value;
              const loading = status === 'loading';
              const loaded = status === 'loaded';
              return (
                <Row
                  key={m.id}
                  start={<Icon name={group.local ? 'cpu' : 'cloud'} size={18} />}
                  title={
                    <span
                      className={
                        group.local
                          ? 'crud-clamp model-row__id'
                          : 'crud-clamp model-row__id font-mono'
                      }
                    >
                      {m.id}
                    </span>
                  }
                  sub={modelDetail(m)}
                  end={
                    <>
                      <StatusLight
                        label={
                          !group.local
                            ? 'Available'
                            : loaded
                              ? 'Loaded'
                              : loading
                                ? 'Loading'
                                : status
                                  ? 'Not loaded'
                                  : 'Status unknown'
                        }
                        tone={
                          !group.local ? 'neutral' : loaded ? 'ok' : loading ? 'neutral' : 'off'
                        }
                        busy={loading}
                      />
                      {!group.local ? null : loaded ? (
                        <Button
                          variant="secondary"
                          size={phone ? 'md' : 'sm'}
                          className="model-row__action"
                          loading={busyId === m.id}
                          onClick={() => void unload(m.id)}
                        >
                          Unload
                        </Button>
                      ) : (
                        <Button
                          variant="secondary"
                          size={phone ? 'md' : 'sm'}
                          className="model-row__action"
                          disabled={loading}
                          onClick={() => void load(m.id)}
                        >
                          Load
                        </Button>
                      )}
                    </>
                  }
                />
              );
            })}
          </Rows>
        </div>
      ))}
      {!models.isPending && !models.isError && shown.length === 0 ? (
        <p className="ui-hint crud-none">
          {query.trim() ? 'Nothing matches.' : 'No models found.'}
        </p>
      ) : null}
      <Rows look="boxed" label="Where models come from" className="model-providers">
        <Row
          start={<Icon name="cloud" size={18} />}
          title="Providers"
          sub="Where the models that are not on this server come from"
          end={<Icon name="chevron-right" size={16} />}
          onPress={() => openSettings('providers')}
        />
      </Rows>

      <HoldScreen open={loadingId !== null} title="Switching models">
        Freeing up memory, then loading {loadingId}. This can take a minute.
      </HoldScreen>
    </SettingsSection>
  );
}
