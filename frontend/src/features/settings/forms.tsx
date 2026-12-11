import { useId, type ReactNode } from 'react';
import { Rows, Toggle, type ToggleProps } from '@archit342000/console-react';

/** One of the parts of the settings page. `id` is what the section list scrolls to. */
export function SettingsSection({
  id,
  title,
  lead,
  leadOnPhone = false,
  children,
}: {
  id: string;
  title: string;
  /** One line under the title saying what this part is. */
  lead?: ReactNode;
  /** Keep the lead on a phone, where a part drops it by default (the hand-off draws it on Providers and the signed-in devices). */
  leadOnPhone?: boolean;
  children: ReactNode;
}) {
  return (
    <section
      id={`settings-${id}`}
      className="set-section"
      aria-labelledby={`settings-${id}-title`}
      data-section={id}
    >
      <h2 id={`settings-${id}-title`} className="set-section__title">
        {title}
      </h2>
      {lead ? (
        <p className={leadOnPhone ? 'ui-hint set-lead set-lead--keep' : 'ui-hint set-lead'}>
          {lead}
        </p>
      ) : null}
      {children}
    </section>
  );
}

/**
 * A small heading inside a section: a typewriter label, grey, with no rule after it (as drawn). `end` is a
 * figure or a note at the right of the same line. `rule` is accepted for older callers and ignored.
 */
export function SubHead({
  children,
  end,
}: {
  children: ReactNode;
  end?: ReactNode;
  rule?: boolean;
}) {
  return (
    <div className={end === undefined ? 'set-sub' : 'set-sub set-sub--plain'}>
      <h3 className="sec">{children}</h3>
      {end === undefined ? null : <span className="set-sub__end">{end}</span>}
    </div>
  );
}

/** A boxed group of setting rows: one panel, its rows ruled apart. `label` names the group for assistive tech. */
export function SettingsGroup({ label, children }: { label: string; children: ReactNode }) {
  return (
    <Rows look="boxed" label={label} className="set-group">
      {children}
    </Rows>
  );
}

/** A row that is one switch, with its name and a line of help (inside a `SettingsGroup`). */
export function ToggleRow(props: ToggleProps) {
  return (
    <div role="listitem" className="set-row">
      <Toggle {...props} />
    </div>
  );
}

/**
 * One setting, a row of a `SettingsGroup`: its name and a line of help on the left, its control on the
 * right (under it on a phone when the control is wide). The control gets the ids to name itself with.
 */
export function SettingRow({
  label,
  hint,
  wide = false,
  children,
}: {
  label: ReactNode;
  hint?: ReactNode;
  /** The control needs room (a slider, a drop-down, a choice of three): it drops under the text on a phone. */
  wide?: boolean;
  children: (ids: { id: string; labelId: string; hintId: string | undefined }) => ReactNode;
}) {
  const id = useId();
  const labelId = `${id}-label`;
  const hintId = hint ? `${id}-hint` : undefined;
  return (
    <div role="listitem" className={wide ? 'set-row set-row--wide' : 'set-row'}>
      <div className="set-row__text">
        <label id={labelId} htmlFor={id} className="set-row__label">
          {label}
        </label>
        {hint ? (
          <div id={hintId} className="ui-hint">
            {hint}
          </div>
        ) : null}
      </div>
      <div className="set-row__control">{children({ id, labelId, hintId })}</div>
    </div>
  );
}

/**
 * A row whose control is one button (Reset memory, Delete all chats): its name and a line of help, and the
 * button, which names itself. Unlike `SettingRow` the words are not a label for the button.
 */
export function ActionRow({
  title,
  hint,
  children,
}: {
  title: ReactNode;
  hint: ReactNode;
  children: ReactNode;
}) {
  return (
    <div role="listitem" className="set-row set-row--wide">
      <div className="set-row__text">
        <div className="set-row__label">{title}</div>
        <div className="ui-hint">{hint}</div>
      </div>
      <div className="set-row__control">{children}</div>
    </div>
  );
}

const TONE_CLASS = {
  info: 'settings-status--info',
  error: 'settings-status--error',
  success: 'settings-status--success',
} as const;

/** One-line result of an action; renders nothing without a message. */
export function Status({
  message,
  tone = 'info',
}: {
  message: string | null;
  tone?: 'info' | 'error' | 'success';
}) {
  if (!message) return null;
  return (
    <div
      role={tone === 'error' ? 'alert' : 'status'}
      className={`settings-status ${TONE_CLASS[tone]}`}
    >
      {message}
    </div>
  );
}
