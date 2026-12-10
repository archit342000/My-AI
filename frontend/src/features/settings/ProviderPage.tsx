import { useRef, useState, type ReactNode } from 'react';
import { useIsFetching, useQueryClient } from '@tanstack/react-query';
import { Button, Checkbox, Facts, Notice, StatusLight, Tag } from '@archit342000/console-react';
import {
  providersApi,
  type ModelChanges,
  type Provider,
  type ProviderModel,
  type RefreshResult,
} from '../../api/providers';
import { settingsKeys } from '../../api/settings';
import { Icon } from '../../components/icons/Icon';
import { trackSave } from '../../lib/save-light';
import {
  errorMessage,
  firstSentence,
  providerKindLabel,
  refreshSummary,
  testSummary,
} from '../../lib/provider-form';
import { SettingsGroup, SubHead, ToggleRow } from './forms';
import { ProviderModelFold } from './ProviderModelFold';
import { usePartHead } from './usePartHead';
import { useLeaveGuard } from './useLeaveGuard';
import {
  REFRESH_FAILED,
  useProviderWrite,
  WAIT_MESSAGE,
  type WriteResult,
} from './useProviderWrite';

/** What the last Test or Refresh said, and what Try again does about it. */
interface Result {
  tone: 'ok' | 'bad';
  text: string;
  /** Try again: for a failure only. */
  again?: () => void;
}

/**
 * A provider's page: its kind, the Enabled switch, Address and Key as facts, Test connection and Refresh
 * models with their result under them, and its models as fold-open boxes. Every write goes through the
 * provider's write guard; Test only reads, so it runs outside the guard but switches every other control
 * off while it runs. The key is never shown: Set, or the plain word None (no key is not a warning).
 */
export function ProviderPage({
  provider,
  newIds,
  onAdded,
  onEdit,
}: {
  provider: Provider;
  /** The models that arrived with a refresh since this page was opened (they carry a New tag). */
  newIds: ReadonlySet<string>;
  onAdded: (ids: string[]) => void;
  onEdit: () => void;
}) {
  const queryClient = useQueryClient();
  const writer = useProviderWrite();
  const { phone } = useLeaveGuard();
  const fetching = useIsFetching({ queryKey: settingsKeys.providers }) > 0;
  const [result, setResult] = useState<Result | null>(null);
  const [testing, setTesting] = useState(false);
  const [enableNew, setEnableNew] = useState(false);
  const local = provider.kind === 'llamacpp';
  const writing = writer.isBusy(provider.id) || fetching;
  const off = writing || testing;
  const editOff = off || writer.needsRetry(provider.id);

  // On a phone the top bar carries this provider's name and Edit provider as an icon.
  usePartHead(provider.name, {
    icon: 'edit',
    label: 'Edit provider',
    onPress: onEdit,
    disabled: editOff,
  });

  /** Runs a write through the guard; a failed write says why under the buttons. */
  async function write(change: () => Promise<unknown>): Promise<WriteResult> {
    const outcome = await writer.run(provider.id, change);
    // A failed re-read has its own line with Try again (below).
    if (!outcome.ok && outcome.message !== REFRESH_FAILED) {
      setResult({ tone: 'bad', text: outcome.message ?? '' });
    }
    return outcome;
  }

  async function test() {
    setTesting(true);
    setResult(null);
    try {
      const tested = await providersApi.test(provider.id);
      setResult({
        tone: tested.ok ? 'ok' : 'bad',
        text: testSummary(tested),
        again: tested.ok ? undefined : () => void test(),
      });
    } catch (error) {
      setResult({
        tone: 'bad',
        text: errorMessage(error, 'The request could not be made. Try again.'),
        again: () => void test(),
      });
    } finally {
      setTesting(false);
    }
  }

  async function refresh() {
    setResult(null);
    let answer: RefreshResult | null = null;
    // The new ids are taken inside the write itself, so a failed re-read afterwards still tags them.
    await write(async () => {
      answer = await trackSave(providersApi.refresh(provider.id, enableNew));
      if (answer.ok) onAdded(answer.added);
    });
    const done = answer as RefreshResult | null;
    if (!done) return;
    setResult(
      done.ok
        ? { tone: 'ok', text: refreshSummary(done) }
        : { tone: 'bad', text: done.message, again: tryRefreshAgain },
    );
  }

  // Try again reads the latest `refresh` (the Enable new models box may have changed since it was drawn).
  const refreshRef = useRef(refresh);
  refreshRef.current = refresh;
  /**
   * Try again after a refresh failed. A provider that waits for its list to be read again is released first
   * (the guard refuses a write meanwhile); one that is not waiting just refreshes.
   */
  function tryRefreshAgain() {
    // A write is running: the refusal stays on screen until it has finished.
    if (writer.isBusy(provider.id) && !writer.needsRetry(provider.id)) return;
    void writer.retry(provider.id).then((outcome) => {
      if (outcome.ok || outcome.message === WAIT_MESSAGE) void refreshRef.current();
    });
  }

  /** One model's change, built from the stored model in the cache now (not from a copy made when drawn). */
  async function saveModel(
    modelId: string,
    make: (stored: ProviderModel) => ModelChanges | null,
  ): Promise<WriteResult | null> {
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

  const on = provider.models.filter((m) => m.enabled).length;
  // The server's own provider has no address to show (it says who sets it) and no key to report.
  const facts: Array<[string, ReactNode]> = local
    ? [['Address', 'Set by the server']]
    : [
        [
          'Address',
          <span key="a" className="font-mono">
            {provider.base_url}
          </span>,
        ],
        [
          'Key',
          provider.has_key ? (
            <StatusLight key="k" label="Set" tone="ok" />
          ) : (
            <span key="k" className="prov-none">
              None
            </span>
          ),
        ],
      ];

  return (
    <div className="prov-page">
      <div className="prov-page__head">
        <Tag>{providerKindLabel(provider.kind)}</Tag>
        {phone ? null : (
          <Button variant="secondary" disabled={editOff} onClick={onEdit}>
            <Icon name="edit" size={18} />
            Edit provider
          </Button>
        )}
      </div>

      <SettingsGroup label={`${provider.name} settings`}>
        <ToggleRow
          checked={provider.enabled}
          disabled={off}
          label="Enabled"
          description="Its models appear in the model picker."
          onChange={(enabled) =>
            void write(() => trackSave(providersApi.update(provider.id, { enabled })))
          }
        />
        <div role="listitem" className="prov-box__facts">
          <Facts facts={facts} className={local ? 'prov-facts' : 'prov-facts prov-facts--stack'} />
        </div>
      </SettingsGroup>

      <div className="prov-actions">
        <Button
          variant="secondary"
          loading={testing}
          disabled={writing}
          onClick={() => void test()}
        >
          <Icon name="zap" size={18} />
          Test connection
        </Button>
        {local ? null : (
          <>
            <Button
              variant="secondary"
              loading={writer.isBusy(provider.id)}
              disabled={off}
              onClick={() => void refresh()}
            >
              <Icon name="refresh-cw" size={18} />
              Refresh models
            </Button>
            <Checkbox checked={enableNew} disabled={off} onChange={setEnableNew}>
              Enable new models
            </Checkbox>
          </>
        )}
      </div>
      {result ? (
        <Notice
          tone={result.tone}
          actionLabel={result.again ? 'Try again' : undefined}
          onAction={result.again}
        >
          {resultText(result.text)}
        </Notice>
      ) : null}
      {writer.needsRetry(provider.id) ? (
        <Notice tone="bad" actionLabel="Try again" onAction={() => void writer.retry(provider.id)}>
          {resultText(REFRESH_FAILED)}
        </Notice>
      ) : null}

      <SubHead
        end={
          provider.models.length === 0 ? undefined : (
            <span className="num">
              {on} of {provider.models.length} on
            </span>
          )
        }
        rule={false}
      >
        Models
      </SubHead>
      {provider.models.length === 0 ? (
        <p className="ui-hint">No models yet. Refresh the list to fetch them.</p>
      ) : (
        <div className="prov-folds">
          {provider.models.map((model) => (
            <ProviderModelFold
              key={model.model_id}
              model={model}
              disabled={off}
              isNew={newIds.has(model.model_id)}
              onSave={saveModel}
            />
          ))}
        </div>
      )}
    </div>
  );
}

/** A result sentence with its first sentence (the answer) in bold, as drawn. */
function resultText(text: string): ReactNode {
  const { lead, rest } = firstSentence(text);
  return (
    <>
      {lead ? <strong>{lead}</strong> : null}
      {rest}
    </>
  );
}
