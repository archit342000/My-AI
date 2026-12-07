import { useState } from 'react';
import { useIsFetching } from '@tanstack/react-query';
import { providersApi, type Provider, type RefreshResult } from '../../api/providers';
import { settingsKeys } from '../../api/settings';
import { Button } from '../../components/ui/Button';
import { Checkbox } from '../../components/ui/Checkbox';
import { Chip } from '../../components/ui/Chip';
import { Toggle } from '../../components/ui/Toggle';
import { trackSave } from '../../lib/save-light';
import {
  errorMessage,
  providerKindLabel,
  refreshSummary,
  testSummary,
} from '../../lib/provider-form';
import { Status } from './forms';
import { ProviderModels } from './ProviderModels';
import { REFRESH_FAILED, useProviderWrite, type WriteResult } from './useProviderWrite';

interface Line {
  text: string;
  tone: 'error' | 'success';
}

/**
 * One provider: what it is, an enable switch, Test, Refresh, Edit and its models. Every write goes
 * through the provider's write guard, so the row's controls stay off until the list has been read
 * again. Test only reads, so it is not part of the guard.
 */
export function ProviderRow({ provider, onEdit }: { provider: Provider; onEdit: () => void }) {
  const writer = useProviderWrite();
  const fetching = useIsFetching({ queryKey: settingsKeys.providers }) > 0;
  const [line, setLine] = useState<Line | null>(null);
  const [testing, setTesting] = useState(false);
  const [enableNew, setEnableNew] = useState(false);
  const [showModels, setShowModels] = useState(false);
  const busy = writer.isBusy(provider.id) || fetching;
  const llamacpp = provider.kind === 'llamacpp';

  /** Runs a write through the guard; a good write clears the old Test and Refresh result. */
  async function write(
    change: () => Promise<unknown>,
    shown?: () => Line | null,
  ): Promise<WriteResult> {
    const result = await writer.run(provider.id, change);
    const done = shown?.() ?? null;
    if (done) setLine(done);
    // A failed re-read has its own line with Retry (below).
    else if (result.message === REFRESH_FAILED) setLine(null);
    else setLine(result.ok ? null : { text: result.message ?? '', tone: 'error' });
    return result;
  }

  async function test() {
    setTesting(true);
    setLine(null);
    try {
      const result = await providersApi.test(provider.id);
      setLine({ text: testSummary(result), tone: result.ok ? 'success' : 'error' });
    } catch (error) {
      setLine({
        text: errorMessage(error, 'The request could not be made. Try again.'),
        tone: 'error',
      });
    } finally {
      setTesting(false);
    }
  }

  function refresh() {
    let outcome: RefreshResult | null = null;
    void write(
      async () => {
        outcome = await trackSave(providersApi.refresh(provider.id, enableNew));
      },
      () => {
        const result = outcome as RefreshResult | null;
        if (!result) return null;
        return result.ok
          ? { text: refreshSummary(result), tone: 'success' }
          : { text: result.message, tone: 'error' };
      },
    );
  }

  return (
    <li className="prov-row">
      <div className="prov-row__head">
        <div className="crud-text">
          <div className="crud-title">
            <span className="crud-title__name" title={provider.name}>
              {provider.name}
            </span>
            <Chip tint>{providerKindLabel(provider.kind)}</Chip>
          </div>
          <div className="ui-hint prov-row__meta">
            <span className="prov-row__addr">{provider.base_url}</span>
            <span className="prov-row__key">· {provider.has_key ? 'Key set' : 'No key'}</span>
          </div>
        </div>
        <div className="prov-row__switch">
          <Toggle
            checked={provider.enabled}
            disabled={busy}
            label={provider.enabled ? 'Enabled' : 'Disabled'}
            onChange={(enabled) =>
              void write(() => trackSave(providersApi.update(provider.id, { enabled })))
            }
          />
        </div>
      </div>
      <div className="prov-actions">
        <Button
          variant="secondary"
          size="sm"
          loading={testing}
          disabled={busy}
          aria-label={`Test ${provider.name}`}
          onClick={() => void test()}
        >
          Test
        </Button>
        {llamacpp ? null : (
          <>
            <Button
              variant="secondary"
              size="sm"
              disabled={busy || testing}
              aria-label={`Refresh models of ${provider.name}`}
              onClick={refresh}
            >
              Refresh
            </Button>
            <Checkbox checked={enableNew} disabled={busy} onChange={setEnableNew}>
              Enable new models
            </Checkbox>
          </>
        )}
        <Button
          variant="quiet"
          size="sm"
          disabled={busy}
          aria-label={`Edit ${provider.name}`}
          onClick={() => {
            setLine(null);
            onEdit();
          }}
        >
          Edit
        </Button>
        <Button
          variant="ghost"
          size="sm"
          aria-expanded={showModels}
          disabled={busy}
          onClick={() => setShowModels((open) => !open)}
        >
          Models ({provider.models.length})
        </Button>
      </div>
      {line ? <Status message={line.text} tone={line.tone} /> : null}
      {writer.needsRetry(provider.id) ? (
        <div className="prov-row__stale">
          <Status message={REFRESH_FAILED} tone="error" />
          <Button variant="secondary" size="sm" onClick={() => void writer.retry(provider.id)}>
            Retry
          </Button>
        </div>
      ) : null}
      {showModels ? <ProviderModels provider={provider} /> : null}
    </li>
  );
}
