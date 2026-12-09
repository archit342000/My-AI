import { useState, type FormEvent } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import {
  invalidateRegistry,
  providersApi,
  type NewProvider,
  type Provider,
} from '../../api/providers';
import { Button } from '../../components/ui/Button';
import { ConfirmDialog } from '../../components/ui/ConfirmDialog';
import { Field, Input } from '../../components/ui/Field';
import { Select } from '../../components/ui/Select';
import { showToast } from '../../components/ui/toast-store';
import { Toggle } from '../../components/ui/Toggle';
import { trackSave } from '../../lib/save-light';
import {
  addressHint,
  errorMessage,
  addressPlaceholder,
  providerChanges,
  providerKindLabel,
  validateProviderForm,
} from '../../lib/provider-form';
import { REFRESH_FAILED, useProviderWrite } from './useProviderWrite';

type NewKind = NewProvider['kind'];
const KIND_OPTIONS = [
  { value: 'openai', label: providerKindLabel('openai') },
  { value: 'anthropic', label: providerKindLabel('anthropic') },
];

/**
 * Add or edit a provider. The key is held in this form's state only: it is sent in the key request,
 * never shown back, never put in a cache, and dropped when the form closes. A new provider is created
 * first and its key set second, because the server takes the key only through its own request.
 */
export function ProviderForm({
  initial,
  onClose,
}: {
  initial: Provider | null;
  onClose: () => void;
}) {
  const queryClient = useQueryClient();
  const writer = useProviderWrite();
  const [name, setName] = useState(initial?.name ?? '');
  const [kind, setKind] = useState<NewKind>('openai');
  const [address, setAddress] = useState(initial?.base_url ?? '');
  const [key, setKey] = useState('');
  const [enabled, setEnabled] = useState(true);
  const [touched, setTouched] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [removing, setRemoving] = useState(false);

  const shownKind = initial?.kind ?? kind;
  const errors = validateProviderForm({ name, address });
  const valid = Object.keys(errors).length === 0;
  const busy = saving || (initial ? writer.isBusy(initial.id) : false);
  // A provider waiting for Retry (its list re-read failed) keeps Save off, but the form can still be closed.
  const stuck = initial ? writer.needsRetry(initial.id) : false;
  // A space around a pasted key is not part of it; a box of spaces is no key.
  const secret = key.trim();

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
      onClose();
    }
  }

  async function edit(provider: Provider) {
    const changes = providerChanges(provider, { name, address });
    const hasChanges = Object.keys(changes).length > 0;
    if (!hasChanges && !secret) {
      onClose();
      return;
    }
    setError(null);
    const result = await writer.run(provider.id, async () => {
      if (hasChanges) await trackSave(providersApi.update(provider.id, changes));
      if (secret) await trackSave(providersApi.setKey(provider.id, secret));
    });
    // A failed re-read is not a failed save: the row's Retry line says it.
    if (result.ok || result.message === REFRESH_FAILED) {
      setKey('');
      onClose();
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
    // The key is gone; the row's Retry line says the list is stale, and the form closes as after a save.
    if (result.message === REFRESH_FAILED) onClose();
    else setError(result.message);
  }

  return (
    <form
      className="crud-form"
      aria-label={initial ? `Edit ${initial.name}` : 'New provider'}
      noValidate
      onSubmit={submit}
    >
      <Field
        label="Name"
        required
        error={touched ? (errors.name ?? null) : null}
        hint="Shown in this list and in the model picker."
      >
        {(c) => (
          <Input
            {...c}
            placeholder="For example: openai"
            value={name}
            onChange={(e) => setName(e.target.value)}
          />
        )}
      </Field>
      {initial ? (
        <p className="ui-hint">Kind: {providerKindLabel(initial.kind)}</p>
      ) : (
        <Field label="Kind" hint="llama.cpp is set up by the server and is not added here.">
          {(c) => (
            <Select
              id={c.id}
              aria-label="Kind"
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
        hint={addressHint(shownKind)}
      >
        {(c) => (
          <Input
            {...c}
            mono
            placeholder={addressPlaceholder(shownKind)}
            value={address}
            onChange={(e) => setAddress(e.target.value)}
          />
        )}
      </Field>
      <Field
        label="Key"
        hint={
          initial?.has_key
            ? 'A key is set. Leave this empty to keep it. The key is never shown.'
            : 'Optional. It is sent once and never shown again.'
        }
      >
        {(c) => (
          <Input
            {...c}
            type="password"
            autoComplete="off"
            value={key}
            onChange={(e) => setKey(e.target.value)}
          />
        )}
      </Field>
      {initial?.has_key ? (
        <div>
          <Button variant="quiet" disabled={busy} onClick={() => setRemoving(true)}>
            Remove key
          </Button>
        </div>
      ) : null}
      {initial ? null : (
        <div className="crud-flags">
          <Toggle
            checked={enabled}
            onChange={setEnabled}
            label="Enabled"
            description="Its models appear in the model picker."
          />
        </div>
      )}
      {error ? (
        <div role="alert" className="crud-error">
          {error}
        </div>
      ) : null}
      <div className="crud-form__foot">
        <Button variant="ghost" disabled={busy && !stuck} onClick={onClose}>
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
          message={`The key for ${initial.name} will be deleted. The provider stops working until a new key is set.`}
          confirmLabel="Remove key"
          danger
          onCancel={() => setRemoving(false)}
          onConfirm={() => void removeKey(initial)}
        />
      ) : null}
    </form>
  );
}
