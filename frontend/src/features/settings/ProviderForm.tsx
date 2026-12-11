import { useEffect, useId, useRef, useState, type FormEvent } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import {
  invalidateRegistry,
  providersApi,
  type NewProvider,
  type Provider,
} from '../../api/providers';
import {
  Button,
  ConfirmDialog,
  Field,
  Input,
  Notice,
  SecretInput,
  SegmentedControl,
  showToast,
} from '@archit342000/console-react';
import { Icon } from '../../components/icons/Icon';
import { trackSave } from '../../lib/save-light';
import {
  addressHint,
  errorMessage,
  addressPlaceholder,
  providerChanges,
  providerKindLabel,
  validateProviderForm,
} from '../../lib/provider-form';
import { SettingsGroup, ToggleRow } from './forms';
import { usePartHead } from './usePartHead';
import { useLeaveGuard } from './useLeaveGuard';
import { REFRESH_FAILED, useProviderWrite } from './useProviderWrite';

type NewKind = NewProvider['kind'];
const KIND_OPTIONS = [
  { value: 'openai', label: providerKindLabel('openai') },
  { value: 'anthropic', label: providerKindLabel('anthropic') },
];

/**
 * Add or edit a provider (Cancel and Save, Save last). The key is held in this form's state only: it is sent
 * in the key request, never shown back, never put in a cache, and dropped when the form closes. A new provider
 * is created first and its key set second, because the server takes the key only through its own request.
 * The server's own llama.cpp provider has no address and no key to set: its form holds the name only.
 * The form closes only through the leave guard (`proceed`), so a changed form never asks twice.
 */
export function ProviderForm({
  initial,
  onDone,
}: {
  initial: Provider | null;
  /** One level up; called by the form once it is safe to leave (after Save, or Cancel and Discard). */
  onDone: () => void;
}) {
  const queryClient = useQueryClient();
  const writer = useProviderWrite();
  const guard = useLeaveGuard();
  const source = useId();
  const [name, setName] = useState(initial?.name ?? '');
  const [kind, setKind] = useState<NewKind>('openai');
  const [address, setAddress] = useState(initial?.base_url ?? '');
  const [key, setKey] = useState('');
  const [enabled, setEnabled] = useState(true);
  const [touched, setTouched] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [removing, setRemoving] = useState(false);

  const local = initial?.kind === 'llamacpp';
  const shownKind = initial?.kind ?? kind;
  const errors = validateProviderForm({ name, address: local ? 'unused' : address });
  const valid = Object.keys(errors).length === 0;
  const busy = saving || guard.moving || (initial ? writer.isBusy(initial.id) : false);
  // A provider waiting for Try again (its list re-read failed) keeps Save off, but the form can still be closed.
  const stuck = initial ? writer.needsRetry(initial.id) : false;
  // A space around a pasted key is not part of it; a box of spaces is no key.
  const secret = key.trim();

  // Whether anything was typed or changed: leaving then asks first.
  const changed = initial
    ? Object.keys(providerChanges(initial, { name, address })).length > 0 ||
      (!local && secret !== '')
    : name !== '' || address !== '' || key !== '' || kind !== 'openai' || !enabled;
  const { setDirty } = guard;
  useEffect(() => setDirty(source, changed), [setDirty, source, changed]);
  useEffect(() => () => setDirty(source, false), [setDirty, source]);
  // A save that ends after the person has left the form must not move them again.
  const mounted = useRef(true);
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);

  // A new provider opens with its Name box focused (as drawn). A touch device is left alone: focus there would
  // raise the keyboard over the form before the person has chosen to type.
  const formRef = useRef<HTMLFormElement>(null);
  useEffect(() => {
    if (initial || !window.matchMedia?.('(hover: hover) and (pointer: fine)').matches) return;
    formRef.current?.querySelector('input')?.focus();
  }, [initial]);

  // On a phone the top bar carries what the form is.
  usePartHead(initial ? `Edit ${initial.name}` : 'New provider');

  function close() {
    if (mounted.current) guard.proceed(source, onDone);
  }

  async function create() {
    setSaving(true);
    setError(null);
    let created = false;
    try {
      const provider = await trackSave(
        providersApi.create({ name: name.trim(), kind, base_url: address.trim(), enabled }),
      );
      created = true;
      if (secret) {
        try {
          await trackSave(providersApi.setKey(provider.id, secret));
        } catch {
          showToast(
            `${name.trim()} was added, but its key was not saved. Edit the provider to set the key again.`,
            'error',
          );
        }
      }
    } catch (err) {
      setError(errorMessage(err, 'The provider could not be saved. Try again.'));
    } finally {
      await invalidateRegistry(queryClient);
      setSaving(false);
    }
    if (created) {
      setKey('');
      close();
    }
  }

  async function edit(provider: Provider) {
    const changes = providerChanges(provider, {
      name,
      address: local ? provider.base_url : address,
    });
    const hasChanges = Object.keys(changes).length > 0;
    if (!hasChanges && !secret) {
      close();
      return;
    }
    setError(null);
    const result = await writer.run(provider.id, async () => {
      if (hasChanges) await trackSave(providersApi.update(provider.id, changes));
      if (secret) await trackSave(providersApi.setKey(provider.id, secret));
    });
    // A failed re-read is not a failed save: the page's Try again line says it.
    if (result.ok || result.message === REFRESH_FAILED) {
      setKey('');
      close();
    } else {
      setError(result.message);
    }
  }

  function submit(event: FormEvent) {
    event.preventDefault();
    setTouched(true);
    if (!valid || busy) return;
    void (initial ? edit(initial) : create());
  }

  async function removeKey(provider: Provider) {
    setRemoving(false);
    setError(null);
    const result = await writer.run(provider.id, () =>
      trackSave(providersApi.clearKey(provider.id)),
    );
    if (result.ok) return;
    // The key is gone; the page's Try again line says the list is stale, and the form closes as after a save.
    if (result.message === REFRESH_FAILED) close();
    else setError(result.message);
  }

  return (
    <form
      ref={formRef}
      className="prov-form"
      aria-label={initial ? `Edit ${initial.name}` : 'New provider'}
      noValidate
      onSubmit={submit}
    >
      <Field
        label="Name"
        required
        error={touched ? (errors.name ?? null) : null}
        hint={
          local
            ? 'The heading its models sit under in the model picker.'
            : 'Shown in this list and in the model picker.'
        }
      >
        {(c) => (
          <Input
            {...c}
            placeholder="openai"
            value={name}
            disabled={guard.moving}
            onChange={(e) => setName(e.target.value)}
          />
        )}
      </Field>
      {local ? null : (
        <>
          {initial ? (
            <Field label="Kind" hint="Chosen when the provider was added. It cannot be changed.">
              {(c) => (
                <span className="prov-locked">
                  <Input {...c} value={providerKindLabel(initial.kind)} disabled readOnly />
                  <Icon name="lock" size={16} className="prov-locked__icon" aria-hidden="true" />
                </span>
              )}
            </Field>
          ) : (
            <Field label="Kind" hint="llama.cpp is set up by the server and is not added here.">
              {() => (
                <SegmentedControl
                  label="Kind"
                  value={kind}
                  options={KIND_OPTIONS}
                  onChange={(value) => setKind(value as NewKind)}
                />
              )}
            </Field>
          )}
          <Field
            label="Address"
            required
            error={touched ? (errors.address ?? null) : null}
            hint={addressHint(shownKind, initial !== null)}
          >
            {(c) => (
              <Input
                {...c}
                mono={address !== ''}
                placeholder={addressPlaceholder(shownKind)}
                value={address}
                disabled={guard.moving}
                onChange={(e) => setAddress(e.target.value)}
              />
            )}
          </Field>
          <Field
            label={
              <>
                Key <span className="prov-optional">optional</span>
              </>
            }
            hint={
              initial?.has_key
                ? 'A key is set and is never shown. Leave this empty to keep it.'
                : 'Some servers need none. It is sent once and never shown again.'
            }
          >
            {(c) => (
              <SecretInput
                {...c}
                autoComplete="off"
                value={key}
                disabled={guard.moving}
                onChange={(e) => setKey(e.target.value)}
              />
            )}
          </Field>
        </>
      )}
      {initial ? null : (
        <SettingsGroup label="New provider settings">
          <ToggleRow
            checked={enabled}
            onChange={setEnabled}
            label="Enabled"
            description="Its models appear in the model picker."
          />
        </SettingsGroup>
      )}
      {error ? <Notice tone="bad">{error}</Notice> : null}
      <div className="crud-form__foot">
        {initial?.has_key && !local ? (
          <Button
            variant="secondary"
            className="crud-form__delete"
            disabled={busy}
            onClick={() => setRemoving(true)}
          >
            <Icon name="trash" size={18} />
            Remove key
          </Button>
        ) : null}
        <Button
          variant="ghost"
          disabled={(busy && !stuck) || guard.moving}
          onClick={() => guard.ask(close)}
        >
          Cancel
        </Button>
        <Button variant="primary" type="submit" loading={saving} disabled={busy}>
          Save
        </Button>
      </div>
      {initial ? (
        <ConfirmDialog
          open={removing}
          title="Remove this key?"
          message={`The key for ${initial.name} will be deleted, and the provider stops working until a new key is set. This cannot be undone.`}
          confirmLabel="Remove key"
          danger
          onCancel={() => setRemoving(false)}
          onConfirm={() => void removeKey(initial)}
        />
      ) : null}
    </form>
  );
}
