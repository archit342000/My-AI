import { useEffect, useState } from 'react';
import type { ModelChanges, ProviderModel } from '../../api/providers';
import { Field, Fold, Input, Tag, Toggle } from '@archit342000/console-react';
import { parseContextWindow, providerModelFacts, withCapability } from '../../lib/provider-form';
import { REFRESH_FAILED, type WriteResult } from './useProviderWrite';

const FLAGS = [
  { key: 'vision', label: 'Vision', line: 'It can look at pictures.' },
  { key: 'tools', label: 'Tools', line: 'It can call tools.' },
  { key: 'thinking', label: 'Thinking', line: 'It can reason before it answers.' },
] as const;

const windowText = (n: number | null) => (n === null ? '' : String(n));

/**
 * One model of a provider as a fold-open box (rule book 7.10): shut, it is the model, what is known about it
 * and its switch; opened in place it holds the context window and what the model can do. Every change is kept
 * at once. The local state is the window text being typed (a new server value replaces it) and its error; each change
 * is built from the stored model when it is made (`onSave` hands it over).
 */
export function ProviderModelFold({
  model,
  disabled,
  isNew,
  onSave,
}: {
  model: ProviderModel;
  disabled: boolean;
  /** Arrived with the last refresh: carries a New tag until the page is left. */
  isNew: boolean;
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
    // A failed re-read is shown by the page's own Try again; the write itself went through.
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
      setText(windowText(model.context_window));
      return;
    }
    void save((stored) =>
      parsed.value === stored.context_window ? null : { context_window: parsed.value },
    );
  }

  return (
    <Fold
      title={model.model_id}
      summary={providerModelFacts(model)}
      stacked
      className="prov-fold"
      end={
        <span className="prov-fold__end">
          {isNew ? <Tag>New</Tag> : null}
          <span className="prov-fold__switch">
            <Toggle
              checked={model.enabled}
              disabled={disabled}
              label={`${model.model_id} is on`}
              onChange={(value) => void save(() => ({ enabled: value }))}
            />
          </span>
        </span>
      }
    >
      <div className="prov-fold__body">
        <Field
          label="Context window"
          hint="In tokens. Leave it empty if it is not known."
          error={error}
        >
          {(c) => (
            <Input
              {...c}
              type="text"
              inputMode="numeric"
              className="prov-fold__window"
              value={text}
              disabled={disabled}
              onChange={(e) => setText(e.target.value)}
              onBlur={commitWindow}
              onKeyDown={(e) => {
                if (e.key === 'Enter') e.currentTarget.blur();
              }}
            />
          )}
        </Field>
        <div className="prov-fold__flags" role="group" aria-label={`What ${model.model_id} can do`}>
          {FLAGS.map(({ key, label, line }) => (
            <Toggle
              key={key}
              checked={Boolean(model.capabilities?.[key])}
              disabled={disabled}
              label={label}
              description={line}
              onChange={(value) =>
                void save((stored) => ({ capabilities: withCapability(stored, key, value) }))
              }
            />
          ))}
        </div>
      </div>
    </Fold>
  );
}
