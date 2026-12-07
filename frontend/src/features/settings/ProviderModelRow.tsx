import { useEffect, useState } from 'react';
import type { ModelChanges, ProviderModel } from '../../api/providers';
import { Checkbox } from '../../components/ui/Checkbox';
import { Input } from '../../components/ui/Field';
import { Toggle } from '../../components/ui/Toggle';
import { parseContextWindow, withCapability } from '../../lib/provider-form';
import { REFRESH_FAILED, type WriteResult } from './useProviderWrite';

const FLAGS = [
  { key: 'vision', label: 'Vision' },
  { key: 'tools', label: 'Tools' },
  { key: 'thinking', label: 'Thinking' },
] as const;

const windowText = (n: number | null) => (n === null ? '' : String(n));

/**
 * One model of a provider: its context window, capability flags and enabled switch. The only local
 * state is the window text being typed, which a new server value replaces; every change is built
 * from the stored model when it is made (`onSave` hands it over), so it starts from what the
 * server holds now.
 */
export function ProviderModelRow({
  model,
  disabled,
  onSave,
}: {
  model: ProviderModel;
  disabled: boolean;
  /** Builds the change from the stored model and sends it; null from `make` sends nothing. */
  onSave: (
    modelId: string,
    make: (stored: ProviderModel) => ModelChanges | null,
  ) => Promise<WriteResult | null>;
}) {
  const [text, setText] = useState(windowText(model.context_window));
  const [error, setError] = useState<string | null>(null);

  // A new value from the server replaces what was typed.
  useEffect(() => setText(windowText(model.context_window)), [model.context_window]);

  async function save(make: (stored: ProviderModel) => ModelChanges | null) {
    setError(null);
    const result = await onSave(model.model_id, make);
    // A failed re-read is shown by the provider's own Retry line; the write itself went through.
    if (result && !result.ok && result.message !== REFRESH_FAILED) {
      setError(result.message);
      // The old value goes back: nothing was saved.
      setText(windowText(model.context_window));
    }
  }

  function commitWindow() {
    const parsed = parseContextWindow(text);
    if (!parsed.ok) {
      setError('Enter a whole number, or leave it empty if the window is unknown.');
      return;
    }
    void save((stored) =>
      parsed.value === stored.context_window ? null : { context_window: parsed.value },
    );
  }

  return (
    <li className="prov-model" aria-label={model.model_id}>
      <span className="prov-model__id font-mono">{model.model_id}</span>
      <div className="prov-model__fields">
        <Input
          type="text"
          inputMode="numeric"
          className="prov-model__window"
          aria-label={`Context window for ${model.model_id}`}
          placeholder="Context window"
          value={text}
          disabled={disabled}
          onChange={(e) => setText(e.target.value)}
          onBlur={commitWindow}
          onKeyDown={(e) => {
            if (e.key === 'Enter') e.currentTarget.blur();
          }}
        />
        <div
          className="prov-model__flags"
          role="group"
          aria-label={`Capabilities of ${model.model_id}`}
        >
          {FLAGS.map(({ key, label }) => (
            <Checkbox
              key={key}
              checked={Boolean(model.capabilities?.[key])}
              disabled={disabled}
              onChange={(value) =>
                void save((stored) => ({ capabilities: withCapability(stored, key, value) }))
              }
            >
              {label}
            </Checkbox>
          ))}
        </div>
        <Toggle
          checked={model.enabled}
          disabled={disabled}
          label="Enabled"
          description={model.model_id}
          onChange={(value) => void save(() => ({ enabled: value }))}
        />
      </div>
      {error ? (
        <div role="alert" className="crud-error">
          {error}
        </div>
      ) : null}
    </li>
  );
}
