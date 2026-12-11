import { useEffect, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useMatch } from 'react-router';
import { modelsApi, personasApi, settingsKeys, SETTINGS_STALE_MS } from '../../../api/settings';
import { Button, Input, SegmentedControl, Select, Slider } from '@archit342000/console-react';
import { thinkingProfileLabel } from '../../../lib/labels';
import { modelSelectOptions } from '../../../lib/model-options';
import { markSaved } from '../../../lib/save-light';
import { useSettingsStore } from '../../../state/settings-store';
import { useChatDetail } from '../../chat/useChatQueries';
import { SettingRow, SettingsGroup, SettingsSection, SubHead, ToggleRow } from '../forms';

const PROFILES = ['general', 'precision', 'none'];
const PROFILE_OPTIONS = PROFILES.map((p) => ({ value: p, label: thinkingProfileLabel(p) }));

const MIN_ANSWER = 256;
const MAX_ANSWER = 32768;

/**
 * The longest answer, as the drawing has it: a plain number box. What is typed is kept when the box
 * is left or Enter is pressed, rounded to a whole number inside the allowed range.
 */
function AnswerLength({
  id,
  label,
  value,
  onChange,
}: {
  id: string;
  label: string;
  value: number;
  onChange: (value: number) => void;
}) {
  const [text, setText] = useState(String(value));
  useEffect(() => setText(String(value)), [value]);
  const commit = () => {
    const n = Math.round(Number(text));
    if (!text.trim() || !Number.isFinite(n)) return setText(String(value));
    const next = Math.min(MAX_ANSWER, Math.max(MIN_ANSWER, n));
    setText(String(next));
    if (next !== value) onChange(next);
  };
  return (
    <Input
      id={id}
      aria-label={label}
      className="set-num"
      type="number"
      min={MIN_ANSWER}
      max={MAX_ANSWER}
      step={256}
      value={text}
      onChange={(e) => setText(e.target.value)}
      onBlur={commit}
      onKeyDown={(e) => e.key === 'Enter' && commit()}
    />
  );
}

/**
 * A sampling value the model can decide itself. A slider cannot be empty, so while none is chosen it rests
 * at a neutral place and the row's hint says the model's own setting is in use; moving it chooses a value,
 * and "Use the model's own" puts it back (the value is then left out of what is sent).
 */
function OptionalSlider({
  label,
  value,
  neutral,
  min,
  max,
  step,
  onChange,
}: {
  label: string;
  value: number | undefined;
  neutral: number;
  min: number;
  max: number;
  step: number;
  onChange: (value: number | undefined) => void;
}) {
  return (
    <div className="set-optional">
      <Slider
        label={label}
        value={value ?? neutral}
        min={min}
        max={max}
        step={step}
        decimals={2}
        onChange={onChange}
      />
      {value === undefined ? null : (
        <Button variant="ghost" size="sm" onClick={() => onChange(undefined)}>
          Use the model's own
        </Button>
      )}
    </div>
  );
}

const OWN_SETTING = "Using the model's own setting. Move the slider to choose one.";

/**
 * Chat: the model, how it thinks, the persona and the sampling values for the next message. Opened
 * from a chat, these are that chat's own values (the section says so) and what new chats start with
 * is listed apart; anywhere else they are the values every new chat starts with.
 */
export function ChatSection() {
  const model = useSettingsStore((s) => s.model);
  const userPreferences = useSettingsStore((s) => s.userPreferences);
  const sampling = useSettingsStore((s) => s.sampling);
  const personaId = useSettingsStore((s) => s.personaId);
  const chatScoped = useSettingsStore((s) => s.chatScoped);
  const defaults = useSettingsStore((s) => s.defaults);
  const store = useSettingsStore.getState;
  const models = useQuery({
    queryKey: settingsKeys.models,
    queryFn: modelsApi.list,
    staleTime: SETTINGS_STALE_MS,
  });
  const personas = useQuery({
    queryKey: settingsKeys.personas,
    queryFn: personasApi.list,
    staleTime: SETTINGS_STALE_MS,
  });
  // The chat beneath the settings page, when there is one: its title says whose values these are.
  const chatId = useMatch('/chat/:chatId')?.params.chatId;
  const chat = useChatDetail(chatId);
  const chatTitle = chat.data?.title || 'this chat';

  /** Runs a setter and lights Saved: these values are kept the moment they change. */
  const apply = (change: () => void) => {
    change();
    markSaved();
  };

  return (
    <SettingsSection
      id="chat"
      title="Chat"
      lead={
        chatScoped
          ? `These apply to "${chatTitle}" from its next message. What new chats start with is further down.`
          : 'Used for the next message, and what every new chat starts with.'
      }
    >
      <SubHead>{chatScoped ? 'This chat' : 'The next message'}</SubHead>
      <SettingsGroup label={chatScoped ? 'This chat' : 'The next message'}>
        <SettingRow label="Model" hint="Answers the next message." wide>
          {({ id }) => (
            <Select
              id={id}
              aria-label="Model"
              placeholder="Choose a model"
              searchable
              searchPlaceholder="Search models"
              value={model ?? ''}
              options={modelSelectOptions(models.data ?? [])}
              onChange={(next) => apply(() => store().setModel(next, next))}
            />
          )}
        </SettingRow>
        <SettingRow
          label="Thinking profile"
          hint="How much the model reasons before it answers."
          wide
        >
          {() => (
            <SegmentedControl
              label="Thinking profile"
              value={sampling.thinking_profile}
              options={PROFILE_OPTIONS}
              onChange={(v) => apply(() => store().setSampling({ thinking_profile: v }))}
            />
          )}
        </SettingRow>
        <SettingRow label="Persona" hint="Its standing instructions apply to new messages." wide>
          {({ id }) => (
            <Select
              id={id}
              aria-label="Persona"
              value={personaId ?? ''}
              options={[
                { value: '', label: 'None' },
                ...(personas.data ?? []).map((p) => ({ value: p.id, label: p.name })),
              ]}
              onChange={(v) => apply(() => store().setPersona(v || null))}
            />
          )}
        </SettingRow>
        <ToggleRow
          checked={userPreferences}
          onChange={(v) => apply(() => store().setUserPreferences(v))}
          label="Use what it remembers about you"
          description="Answers draw on your saved memory and preferences."
        />
      </SettingsGroup>

      <SubHead>Sampling</SubHead>
      <SettingsGroup label="Sampling">
        <SettingRow
          label="Longest answer"
          hint="In tokens, roughly three-quarters of a word each."
          wide
        >
          {({ id }) => (
            <AnswerLength
              id={id}
              label="Longest answer"
              value={sampling.max_tokens}
              onChange={(v) => apply(() => store().setSampling({ max_tokens: v }))}
            />
          )}
        </SettingRow>
        <SettingRow label="Thinking budget" hint="The most tokens it may spend reasoning." wide>
          {() => (
            <Slider
              label="Thinking budget"
              value={sampling.thinking_budget_tokens}
              min={0}
              max={8000}
              step={100}
              decimals={0}
              onChange={(v) => apply(() => store().setSampling({ thinking_budget_tokens: v }))}
            />
          )}
        </SettingRow>
        <SettingRow
          label="Temperature"
          hint={
            sampling.temperature === undefined
              ? OWN_SETTING
              : 'Lower is steadier, higher is more varied.'
          }
          wide
        >
          {() => (
            <OptionalSlider
              label="Temperature"
              value={sampling.temperature}
              neutral={1}
              min={0}
              max={2}
              step={0.05}
              onChange={(v) => apply(() => store().setSampling({ temperature: v }))}
            />
          )}
        </SettingRow>
        <SettingRow
          label="Top P"
          hint={
            sampling.top_p === undefined
              ? OWN_SETTING
              : 'Lower keeps to the likeliest words, higher lets more through.'
          }
          wide
        >
          {() => (
            <OptionalSlider
              label="Top P"
              value={sampling.top_p}
              neutral={0.5}
              min={0}
              max={1}
              step={0.05}
              onChange={(v) => apply(() => store().setSampling({ top_p: v }))}
            />
          )}
        </SettingRow>
      </SettingsGroup>

      {chatScoped ? (
        <>
          <SubHead>New chats start with</SubHead>
          <SettingsGroup label="New chats start with">
            <SettingRow label="Thinking profile" wide>
              {() => (
                <SegmentedControl
                  label="Thinking profile for new chats"
                  value={defaults.sampling.thinking_profile}
                  options={PROFILE_OPTIONS}
                  onChange={(v) => apply(() => store().setDefaults({ thinking_profile: v }))}
                />
              )}
            </SettingRow>
            <ToggleRow
              checked={defaults.userPreferences}
              onChange={(on) => apply(() => store().setDefaults({ userPreferences: on }))}
              label="Use what it remembers about you"
              description="New chats draw on your saved memory and preferences."
            />
            <SettingRow label="Longest answer" wide>
              {({ id }) => (
                <AnswerLength
                  id={id}
                  label="Longest answer in new chats"
                  value={defaults.sampling.max_tokens}
                  onChange={(v) => apply(() => store().setDefaults({ max_tokens: v }))}
                />
              )}
            </SettingRow>
            <SettingRow label="Thinking budget" wide>
              {() => (
                <Slider
                  label="Thinking budget in new chats"
                  value={defaults.sampling.thinking_budget_tokens}
                  min={0}
                  max={8000}
                  step={100}
                  decimals={0}
                  onChange={(v) => apply(() => store().setDefaults({ thinking_budget_tokens: v }))}
                />
              )}
            </SettingRow>
          </SettingsGroup>
        </>
      ) : null}
    </SettingsSection>
  );
}
