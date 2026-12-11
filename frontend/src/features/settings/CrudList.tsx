import { useCallback, useEffect, useId, useRef, useState, type ReactNode } from 'react';
import {
  Button,
  ConfirmDialog,
  ConfirmRow,
  IconButton,
  Row,
  Rows,
  showToast,
  Tag,
  Tooltip,
} from '@archit342000/console-react';
import { Icon } from '../../components/icons/Icon';
import type { IconName } from '../../components/icons/icon-paths';
import { failedSave } from '../../lib/save-light';
import { useLeaveGuard } from './useLeaveGuard';
import { useSubScreen } from './useSubScreen';

/** What a form needs from the list it belongs to (see `CrudList`). */
export interface FormFooter {
  formId: string;
  setCanSave: (canSave: boolean) => void;
  /** The form reports whether it holds changes that are not saved (leaving it then asks first). */
  setDirty: (dirty: boolean) => void;
}

export interface CrudRow {
  id: string;
  title: string;
  /** Shows the title in the typewriter face (a skill's /name). */
  mono?: boolean;
  /** A small tinted label at the end of the row (a tag, "Default"). */
  tag?: string;
  /** One line under the title. */
  subtitle?: string;
  /** The whole text, shown as a tip on the title. */
  fullText?: string;
}

/** A name as it reads in a question: long ones are cut with one ellipsis character. */
const shortened = (text: string, max = 60) =>
  text.length > max ? `${text.slice(0, max - 1).trimEnd()}…` : text;

/**
 * The add / edit / delete list of the settings page (personas, skills, memory): boxed rows and a form that
 * opens in place under the list (on a phone the form is a screen of its own). Two ways to work a row:
 * - `open` (personas, skills): the whole row opens its form, with an arrow at its end; Delete is in the
 *   form, apart on the left, and asks first in a pop-up.
 * - `remove` (memory): the row's text opens its form and its bin turns the row into the question, with no
 *   pop-up.
 * A form with changes asks before it is thrown away (Cancel, New, another row).
 */
export function CrudList<T>({
  noun,
  label,
  items,
  describe,
  renderForm,
  onDelete,
  emptyText,
  toolbar,
  filtering = false,
  loading = false,
  rowAction = 'open',
  icon,
}: {
  /** Singular name of an item, used in "New persona" and "Delete this persona?". */
  noun: string;
  /** Names the list for assistive tech ("Personas"). */
  label: string;
  items: T[];
  describe: (item: T) => CrudRow;
  /**
   * Form for one item; call `onDone` after a successful save to close it. The list draws Cancel and
   * Save: give the `<form>` the `formId` so Save submits it, report through `setCanSave` whether the form
   * may be submitted right now, and through `setDirty` whether it holds changes.
   */
  renderForm: (initial: T | null, onDone: () => void, footer: FormFooter) => ReactNode;
  onDelete: (item: T) => Promise<void>;
  emptyText: string;
  /** Search and filter controls shown above the list. */
  toolbar?: ReactNode;
  /** True while the toolbar narrows the list: an empty list then says nothing matches. */
  filtering?: boolean;
  loading?: boolean;
  rowAction?: 'open' | 'remove';
  /** A small picture at the start of each row. */
  icon?: IconName;
}) {
  const guard = useLeaveGuard();
  const source = useId();
  const [editing, setEditing] = useState<{ item: T | null; key: string } | null>(null);
  const [toDelete, setToDelete] = useState<T | null>(null);
  const [asking, setAsking] = useState<string | null>(null);
  const [removing, setRemoving] = useState(false);
  const [canSave, setCanSave] = useState(true);
  const formId = useId();
  const form = useRef<HTMLDivElement>(null);
  const add = useRef<HTMLButtonElement>(null);
  const editingKey = editing?.key ?? null;
  const wasEditing = useRef<string | null>(null);
  const { setDirty: reportDirty } = guard;
  const setDirty = useCallback(
    (dirty: boolean) => reportDirty(source, dirty),
    [reportDirty, source],
  );
  // A closed list or form holds no changes.
  useEffect(() => () => reportDirty(source, false), [reportDirty, source]);
  useEffect(() => {
    if (editingKey === null) reportDirty(source, false);
  }, [editingKey, reportDirty, source]);
  // Opening the form moves to its first field; closing it returns to the New button.
  useEffect(() => {
    if (wasEditing.current === editingKey) return;
    const closed = editingKey === null;
    wasEditing.current = editingKey;
    if (closed) add.current?.focus();
    else form.current?.querySelector<HTMLElement>('input, textarea, select')?.focus();
  }, [editingKey]);

  /** Opens a form (or closes it, for null), asking first when the open one holds changes. */
  const show = (next: { item: T | null; key: string } | null) => {
    if (next && editing?.key === next.key) return;
    guard.ask(() => {
      setAsking(null);
      setEditing(next);
    });
  };
  // On a phone an open form is a screen of its own: the list is out of the way, the top bar names the form.
  const formScreen = guard.phone && editing !== null;
  useSubScreen(formScreen, `${editing?.item ? 'Edit' : 'New'} ${noun}`, () => show(null));
  const toDeleteTitle = toDelete ? describe(toDelete).title : '';
  const subject = `The ${noun}`;

  /** Closes the form only when it is still the one for `item` (a late answer must not close another form). */
  const closeFormOf = (item: T) => setEditing((cur) => (cur?.item === item ? null : cur));

  async function remove(item: T) {
    setRemoving(true);
    try {
      await onDelete(item);
      setAsking(null);
      // A form open on the removed item goes with it: saving it would update something that is gone.
      closeFormOf(item);
    } catch (e: unknown) {
      setAsking(null);
      showToast(failedSave(subject, e, 'removed'), 'error');
    } finally {
      setRemoving(false);
    }
  }

  return (
    <div className="crud">
      {formScreen ? null : (
        <div className="crud-head">
          {toolbar ? <div className="crud-toolbar">{toolbar}</div> : null}
          <Button
            ref={add}
            variant="secondary"
            className="crud-new"
            onClick={() => show({ item: null, key: 'new' })}
          >
            <Icon name="plus" size={18} />
            New <span className="crud-new__noun">{noun}</span>
          </Button>
        </div>
      )}
      {items.length === 0 && !loading && !formScreen ? (
        <p className="ui-hint crud-none">{filtering ? 'Nothing matches.' : emptyText}</p>
      ) : null}
      {loading && !formScreen ? (
        <p className="ui-hint crud-none" role="status">
          Loading
        </p>
      ) : null}
      {items.length > 0 && !formScreen ? (
        <Rows look="boxed" label={label} className="crud-rows">
          {items.map((item) => {
            const d = describe(item);
            if (rowAction === 'remove' && asking === d.id) {
              return (
                <ConfirmRow
                  key={d.id}
                  question={`Remove "${shortened(d.title)}"? This cannot be undone.${
                    guard.dirty && editing?.item === item ? ' Your unsaved changes go too.' : ''
                  }`}
                  confirmLabel={`Remove ${noun}`}
                  busy={removing}
                  onConfirm={() => void remove(item)}
                  onKeep={() => setAsking(null)}
                />
              );
            }
            const clamp = rowAction === 'remove' ? 'crud-clamp crud-clamp--one' : 'crud-clamp';
            const text = <span className={d.mono ? `${clamp} font-mono` : clamp}>{d.title}</span>;
            const title = d.fullText ? <Tooltip content={d.fullText}>{text}</Tooltip> : text;
            const tag = d.tag ? <Tag>{d.tag}</Tag> : null;
            return rowAction === 'open' ? (
              <Row
                key={d.id}
                start={icon ? <Icon name={icon} size={18} /> : undefined}
                title={title}
                sub={d.subtitle}
                end={
                  <>
                    {tag}
                    <Icon name="chevron-right" size={16} />
                  </>
                }
                selected={editing?.key === d.id}
                onPress={() => show({ item, key: d.id })}
              />
            ) : (
              <Row
                key={d.id}
                title={
                  // The text itself opens the form: a memory row carries one bin, no pencil.
                  <button
                    type="button"
                    className="crud-edit"
                    aria-label={`Edit ${d.title}`}
                    onClick={() => show({ item, key: d.id })}
                  >
                    {title}
                  </button>
                }
                sub={d.subtitle}
                selected={editing?.key === d.id}
                end={
                  <>
                    {tag}
                    <IconButton
                      icon="trash"
                      label={`Remove ${d.title}`}
                      size="sm"
                      onClick={() => setAsking(d.id)}
                    />
                  </>
                }
              />
            );
          })}
        </Rows>
      ) : null}
      {editing ? (
        <div
          ref={form}
          className="crud-form"
          role="group"
          aria-label={editing.item ? `Edit ${noun}` : `New ${noun}`}
        >
          {/* Keyed, so opening another item starts its form afresh. */}
          <div key={editing.key}>
            {renderForm(
              editing.item,
              // A save that ends late closes its own form, not one opened since.
              () => setEditing((cur) => (cur?.key === editing.key ? null : cur)),
              { formId, setCanSave, setDirty },
            )}
          </div>
          <div className="crud-form__foot">
            {editing.item && rowAction === 'open' ? (
              <Button
                variant="secondary"
                className="crud-form__delete"
                disabled={removing}
                onClick={() => setToDelete(editing.item)}
              >
                <Icon name="trash" size={18} />
                Delete
              </Button>
            ) : null}
            <Button variant="ghost" onClick={() => show(null)}>
              Cancel
            </Button>
            <Button variant="primary" type="submit" form={formId} disabled={!canSave || removing}>
              Save
            </Button>
          </div>
        </div>
      ) : null}
      <ConfirmDialog
        open={toDelete !== null}
        title={`Delete this ${noun}?`}
        message={`"${toDeleteTitle}" will be removed. This cannot be undone.`}
        confirmLabel={`Delete ${noun}`}
        danger
        onCancel={() => setToDelete(null)}
        onConfirm={() => {
          const target = toDelete;
          setToDelete(null);
          if (!target) return;
          // The form closes once the delete went through: a refused delete keeps what was typed.
          setRemoving(true);
          Promise.resolve()
            .then(() => onDelete(target))
            .then(() => closeFormOf(target))
            .catch((e: unknown) => showToast(failedSave(subject, e, 'deleted'), 'error'))
            .finally(() => setRemoving(false));
        }}
      />
    </div>
  );
}
