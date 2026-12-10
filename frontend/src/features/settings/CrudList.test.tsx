import { afterEach, describe, expect, it, vi } from 'vitest';
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { useEffect, useState } from 'react';
import { useToastStore } from '@archit342000/console-react';
import { renderWithDataRouter } from '../../test/render';
import { CrudList, type FormFooter } from './CrudList';
import { LeaveGuardProvider } from './LeaveGuardProvider';
import { SubScreenContext, type SubScreen } from './SubScreenContext';
import { resetViewport, setPhone } from '../../test/viewport';

type Item = { id: string; name: string };
const items: Item[] = [
  { id: '1', name: 'Alpha' },
  { id: '2', name: 'Beta' },
];

function props(overrides: Partial<Parameters<typeof CrudList<Item>>[0]> = {}) {
  return {
    noun: 'thing',
    label: 'Things',
    items,
    describe: (i: Item) => ({ id: i.id, title: i.name, subtitle: `id ${i.id}` }),
    renderForm: (initial: Item | null, onDone: () => void) => (
      <div>
        <span>form:{initial?.name ?? 'new'}</span>
        <button onClick={onDone}>done</button>
      </div>
    ),
    onDelete: vi.fn(async () => undefined),
    emptyText: 'Nothing here',
    ...overrides,
  };
}
function setup(overrides: Partial<Parameters<typeof CrudList<Item>>[0]> = {}) {
  const p = props(overrides);
  render(<CrudList<Item> {...p} />);
  return p;
}
const row = (name: string) => screen.getByRole('button', { name: new RegExp(`^${name}\\b`) });
const confirmDelete = () =>
  fireEvent.click(
    within(screen.getByRole('dialog', { name: 'Delete this thing?' })).getByRole('button', {
      name: 'Delete thing',
    }),
  );
const toasts = () => useToastStore.getState().toasts.map((t) => t.message);

/** A form with one box; typing in it makes the form hold changes. */
function TypingForm({ footer }: { footer: FormFooter }) {
  const [text, setText] = useState('');
  const { setDirty } = footer;
  useEffect(() => setDirty(text !== ''), [text, setDirty]);
  return (
    <form id={footer.formId}>
      <input aria-label="name" value={text} onChange={(e) => setText(e.target.value)} />
    </form>
  );
}

describe('CrudList', () => {
  it('lists items in a boxed list with subtitles, a tag and a typewriter title when asked', () => {
    setup({
      describe: (i) => ({
        id: i.id,
        title: i.name,
        subtitle: `id ${i.id}`,
        tag: 'style',
        mono: true,
      }),
    });
    expect(screen.getByRole('list', { name: 'Things' })).toBeTruthy();
    expect(screen.getByText('Alpha').className).toContain('font-mono');
    expect(screen.getByText('id 2')).toBeTruthy();
    expect(screen.getAllByText('style')).toHaveLength(2);
  });

  it('shows the toolbar above the list and says nothing matches while it is filtering', () => {
    setup({ items: [], filtering: true, toolbar: <input aria-label="search" /> });
    expect(screen.getByLabelText('search')).toBeTruthy();
    expect(screen.getByText('Nothing matches.')).toBeTruthy();
    expect(screen.queryByText('Nothing here')).toBeNull();
  });

  it('shows the empty text when there are no items, and says so while loading instead', () => {
    const { unmount } = render(
      <CrudList<Item> {...props({ items: [], renderForm: () => null })} />,
    );
    expect(screen.getByText('Nothing here')).toBeTruthy();
    unmount();
    setup({ items: [], loading: true });
    expect(screen.queryByText('Nothing here')).toBeNull();
    expect(screen.getByRole('status')).toHaveTextContent('Loading');
  });

  it('"New thing" opens the form in place, under the list that stays; done closes it', () => {
    setup();
    fireEvent.click(screen.getByRole('button', { name: 'New thing' }));
    expect(screen.getByRole('group', { name: 'New thing' })).toHaveTextContent('form:new');
    expect(screen.getByText('Alpha')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'done' }));
    expect(screen.queryByRole('group', { name: 'New thing' })).toBeNull();
  });

  it('a row opens its form when pressed, and carries no pencil and no bin', () => {
    setup();
    expect(screen.queryByRole('button', { name: /^Edit / })).toBeNull();
    expect(screen.queryByRole('button', { name: /^Delete / })).toBeNull();
    fireEvent.click(row('Beta'));
    expect(screen.getByRole('group', { name: 'Edit thing' })).toHaveTextContent('form:Beta');
    expect(row('Beta')).toHaveAttribute('aria-current', 'true');
  });

  it('the form foot has Delete apart on the left (editing only), then Cancel, then Save last', () => {
    setup();
    fireEvent.click(screen.getByRole('button', { name: 'New thing' }));
    const foot = () =>
      Array.from(
        (screen.getByRole('group') as HTMLElement).querySelectorAll('.crud-form__foot button'),
      ).map((b) => b.textContent);
    expect(foot()).toEqual(['Cancel', 'Save']);
    fireEvent.click(screen.getByRole('button', { name: 'Cancel' }));
    expect(screen.queryByRole('group')).toBeNull();
    fireEvent.click(row('Alpha'));
    expect(foot()).toEqual(['Delete', 'Cancel', 'Save']);
  });

  it('pressing another row starts its form afresh', () => {
    function Form({ initial }: { initial: Item | null }) {
      const [text, setText] = useState(initial?.name ?? '');
      return <input aria-label="name" value={text} onChange={(e) => setText(e.target.value)} />;
    }
    setup({ renderForm: (initial) => <Form initial={initial} /> });
    fireEvent.click(row('Beta'));
    fireEvent.change(screen.getByLabelText('name'), { target: { value: 'typed' } });
    fireEvent.click(row('Alpha'));
    expect((screen.getByLabelText('name') as HTMLInputElement).value).toBe('Alpha');
  });

  it('opening the form moves to its first field; closing it returns to the New button', async () => {
    setup({
      renderForm: (_initial, _onDone, footer) => (
        <form id={footer.formId}>
          <input aria-label="field" />
        </form>
      ),
    });
    fireEvent.click(screen.getByRole('button', { name: 'New thing' }));
    await waitFor(() => expect(document.activeElement).toBe(screen.getByLabelText('field')));
    fireEvent.click(screen.getByRole('button', { name: 'Cancel' }));
    await waitFor(() =>
      expect(document.activeElement).toBe(screen.getByRole('button', { name: 'New thing' })),
    );
  });

  it('Save submits the form by id and is off while the form says it cannot be saved', () => {
    const onSubmit = vi.fn((e: { preventDefault: () => void }) => e.preventDefault());
    function Form({ footer }: { footer: FormFooter }) {
      const [ok, setOk] = useState(false);
      const { setCanSave } = footer;
      useEffect(() => setCanSave(ok), [ok, setCanSave]);
      return (
        <form id={footer.formId} onSubmit={onSubmit}>
          <button type="button" onClick={() => setOk(true)}>
            make valid
          </button>
        </form>
      );
    }
    setup({ renderForm: (_initial, _onDone, footer) => <Form footer={footer} /> });
    fireEvent.click(screen.getByRole('button', { name: 'New thing' }));
    const save = screen.getByRole('button', { name: 'Save' }) as HTMLButtonElement;
    expect(save.disabled).toBe(true);
    fireEvent.click(screen.getByRole('button', { name: 'make valid' }));
    expect(save.disabled).toBe(false);
    fireEvent.click(save);
    expect(onSubmit).toHaveBeenCalledTimes(1);
  });

  it('Delete in the form asks first, naming the item, then calls onDelete and closes the form', async () => {
    const p = setup();
    fireEvent.click(row('Alpha'));
    fireEvent.click(screen.getByRole('button', { name: 'Delete' }));
    expect(screen.getByText('"Alpha" will be removed. This cannot be undone.')).toBeTruthy();
    expect(p.onDelete).not.toHaveBeenCalled();
    confirmDelete();
    await waitFor(() => expect(p.onDelete).toHaveBeenCalledWith(items[0]));
    expect(screen.queryByRole('group', { name: 'Edit thing' })).toBeNull();
  });

  it('cancelling delete keeps the item and its form', () => {
    const p = setup();
    fireEvent.click(row('Alpha'));
    fireEvent.click(screen.getByRole('button', { name: 'Delete' }));
    fireEvent.click(
      within(screen.getByRole('dialog', { name: 'Delete this thing?' })).getByRole('button', {
        name: 'Cancel',
      }),
    );
    expect(p.onDelete).not.toHaveBeenCalled();
    expect(screen.getByRole('group', { name: 'Edit thing' })).toBeTruthy();
  });

  it('a delete that fails says what happened and what to do', async () => {
    useToastStore.setState({ toasts: [] });
    const p = setup({
      onDelete: vi.fn(async () => {
        throw new Error('server 500');
      }),
    });
    fireEvent.click(row('Alpha'));
    fireEvent.click(screen.getByRole('button', { name: 'Delete' }));
    confirmDelete();
    await waitFor(() => expect(p.onDelete).toHaveBeenCalled());
    await waitFor(() => expect(toasts()).toContain('The thing could not be deleted. Try again.'));
  });

  it('while a delete is on its way the form cannot be deleted or saved again', async () => {
    let finish: () => void = () => undefined;
    setup({
      onDelete: vi.fn(
        () => new Promise<undefined>((resolve) => (finish = () => resolve(undefined))),
      ),
    });
    fireEvent.click(row('Alpha'));
    fireEvent.click(screen.getByRole('button', { name: 'Delete' }));
    confirmDelete();
    await waitFor(() =>
      expect((screen.getByRole('button', { name: 'Delete' }) as HTMLButtonElement).disabled).toBe(
        true,
      ),
    );
    expect((screen.getByRole('button', { name: 'Save' }) as HTMLButtonElement).disabled).toBe(true);
    finish();
    await waitFor(() => expect(screen.queryByRole('group', { name: 'Edit thing' })).toBeNull());
  });

  it('a delete the server refuses keeps the form and what was typed in it', async () => {
    useToastStore.setState({ toasts: [] });
    setup({
      onDelete: vi.fn(async () => {
        throw new Error('refused');
      }),
      renderForm: (_i, _onDone, footer) => <TypingForm footer={footer} />,
    });
    fireEvent.click(row('Alpha'));
    fireEvent.change(screen.getByLabelText('name'), { target: { value: 'unsaved words' } });
    fireEvent.click(screen.getByRole('button', { name: 'Delete' }));
    confirmDelete();
    await waitFor(() => expect(toasts()).toContain('The thing could not be deleted. Try again.'));
    expect((screen.getByLabelText('name') as HTMLInputElement).value).toBe('unsaved words');
  });

  it('a save that ends late closes only its own form, not the one opened meanwhile', () => {
    const done: Record<string, () => void> = {};
    setup({
      renderForm: (initial, onDone) => {
        if (initial) done[initial.name] = onDone;
        return <span>form:{initial?.name ?? 'new'}</span>;
      },
    });
    fireEvent.click(row('Alpha'));
    fireEvent.click(row('Beta'));
    act(() => done.Alpha?.());
    expect(screen.getByRole('group', { name: 'Edit thing' })).toHaveTextContent('form:Beta');
    act(() => done.Beta?.());
    expect(screen.queryByRole('group', { name: 'Edit thing' })).toBeNull();
  });

  describe('rows that are removed in place', () => {
    const remove = (over: Partial<Parameters<typeof CrudList<Item>>[0]> = {}) =>
      setup({ rowAction: 'remove', ...over });

    it('a row has one bin and no pencil; its text opens the form', () => {
      remove();
      expect(screen.getByRole('button', { name: 'Remove Alpha' })).toBeTruthy();
      // Besides its bin, the row has only its text, which is the way into the form.
      const first = screen.getAllByRole('listitem')[0] as HTMLElement;
      expect(
        within(first)
          .getAllByRole('button')
          .map((b) => b.getAttribute('aria-label')),
      ).toEqual(['Edit Alpha', 'Remove Alpha']);
      fireEvent.click(screen.getByRole('button', { name: 'Edit Alpha' }));
      expect(screen.getByRole('group', { name: 'Edit thing' })).toBeTruthy();
    });

    it('the bin turns the row into the question, with no pop-up; Keep puts the row back', () => {
      const p = remove();
      fireEvent.click(screen.getByRole('button', { name: 'Remove Alpha' }));
      expect(screen.queryByRole('dialog')).toBeNull();
      const question = screen.getByRole('group', { name: /Remove "Alpha"\?/ });
      expect(question).toHaveTextContent('Remove "Alpha"? This cannot be undone.');
      expect(within(question).getByRole('button', { name: 'Remove thing' })).toBeTruthy();
      expect(document.activeElement).toBe(within(question).getByRole('button', { name: 'Keep' }));
      fireEvent.click(within(question).getByRole('button', { name: 'Keep' }));
      expect(screen.getByRole('button', { name: 'Remove Alpha' })).toBeTruthy();
      expect(p.onDelete).not.toHaveBeenCalled();
    });

    it('Escape keeps, and only one row asks at a time', () => {
      const p = remove();
      fireEvent.click(screen.getByRole('button', { name: 'Remove Alpha' }));
      fireEvent.click(screen.getByRole('button', { name: 'Remove Beta' }));
      expect(screen.getAllByRole('group', { name: /^Remove "/ })).toHaveLength(1);
      fireEvent.keyDown(screen.getByRole('button', { name: 'Keep' }), { key: 'Escape' });
      expect(screen.queryByRole('group', { name: /^Remove "/ })).toBeNull();
      expect(p.onDelete).not.toHaveBeenCalled();
    });

    it('a long name is shortened in the question, with one ellipsis character', () => {
      const long = 'A'.repeat(120);
      remove({ items: [{ id: '9', name: long }] });
      fireEvent.click(screen.getByRole('button', { name: `Remove ${long}` }));
      const question = screen.getByRole('group', { name: /^Remove "/ });
      expect(question.textContent).toContain('…');
      expect(question.textContent).not.toContain(long);
    });

    it('removing the item that is open in the form closes the form', async () => {
      remove();
      fireEvent.click(screen.getByRole('button', { name: 'Edit Alpha' }));
      expect(screen.getByRole('group', { name: 'Edit thing' })).toBeTruthy();
      fireEvent.click(screen.getByRole('button', { name: 'Remove Alpha' }));
      fireEvent.click(screen.getByRole('button', { name: 'Remove thing' }));
      await waitFor(() => expect(screen.queryByRole('group', { name: 'Edit thing' })).toBeNull());
    });

    it('removing another item leaves the open form alone', async () => {
      const p = remove();
      fireEvent.click(screen.getByRole('button', { name: 'Edit Alpha' }));
      fireEvent.click(screen.getByRole('button', { name: 'Remove Beta' }));
      fireEvent.click(screen.getByRole('button', { name: 'Remove thing' }));
      await waitFor(() => expect(p.onDelete).toHaveBeenCalledWith(items[1]));
      expect(screen.getByRole('group', { name: 'Edit thing' })).toBeTruthy();
    });

    it('says when unsaved changes in an open form of that item go with it', () => {
      const p = props({
        rowAction: 'remove',
        renderForm: (_i, _d, footer) => <TypingForm footer={footer} />,
      });
      renderWithDataRouter(
        <LeaveGuardProvider>
          <CrudList<Item> {...p} />
        </LeaveGuardProvider>,
      );
      fireEvent.click(screen.getByRole('button', { name: 'Edit Alpha' }));
      fireEvent.change(screen.getByLabelText('name'), { target: { value: 'typed' } });
      fireEvent.click(screen.getByRole('button', { name: 'Remove Alpha' }));
      expect(screen.getByRole('group', { name: /^Remove "Alpha"\?/ })).toHaveTextContent(
        'Your unsaved changes go too.',
      );
    });

    it('confirming removes the item', async () => {
      const p = remove();
      fireEvent.click(screen.getByRole('button', { name: 'Remove Alpha' }));
      fireEvent.click(screen.getByRole('button', { name: 'Remove thing' }));
      await waitFor(() => expect(p.onDelete).toHaveBeenCalledWith(items[0]));
    });

    it('a removal that fails says what happened and what to do, and the row comes back', async () => {
      useToastStore.setState({ toasts: [] });
      remove({
        onDelete: vi.fn(async () => {
          throw new Error('server 500');
        }),
      });
      fireEvent.click(screen.getByRole('button', { name: 'Remove Alpha' }));
      fireEvent.click(screen.getByRole('button', { name: 'Remove thing' }));
      await waitFor(() => expect(toasts()).toContain('The thing could not be removed. Try again.'));
      expect(screen.getByRole('button', { name: 'Remove Alpha' })).toBeTruthy();
    });
  });

  describe('leaving a form with changes', () => {
    function guarded() {
      const p = props({
        renderForm: (_i, onDone, footer) => (
          <>
            <TypingForm footer={footer} />
            <button onClick={onDone}>saved</button>
          </>
        ),
      });
      renderWithDataRouter(
        <LeaveGuardProvider>
          <CrudList<Item> {...p} />
        </LeaveGuardProvider>,
      );
    }
    const type = (value: string) =>
      fireEvent.change(screen.getByLabelText('name'), { target: { value } });
    const question = () => screen.queryByRole('dialog', { name: 'Discard your changes?' });

    it('Cancel asks first when the form holds changes; Cancel in the question keeps it', async () => {
      guarded();
      fireEvent.click(screen.getByRole('button', { name: 'New thing' }));
      type('x');
      fireEvent.click(screen.getByRole('button', { name: 'Cancel' }));
      const dialog = await screen.findByRole('dialog', { name: 'Discard your changes?' });
      fireEvent.click(within(dialog).getByRole('button', { name: 'Cancel' }));
      await waitFor(() => expect(question()).toBeNull());
      expect((screen.getByLabelText('name') as HTMLInputElement).value).toBe('x');
    });

    it('Discard changes closes the form; another row and New ask the same way', async () => {
      guarded();
      fireEvent.click(row('Alpha'));
      type('x');
      fireEvent.click(row('Beta'));
      fireEvent.click(
        within(await screen.findByRole('dialog', { name: 'Discard your changes?' })).getByRole(
          'button',
          { name: 'Discard changes' },
        ),
      );
      await waitFor(() => expect(question()).toBeNull());
      // Beta's form began afresh.
      expect((screen.getByLabelText('name') as HTMLInputElement).value).toBe('');
      type('y');
      fireEvent.click(screen.getByRole('button', { name: 'New thing' }));
      expect(await screen.findByRole('dialog', { name: 'Discard your changes?' })).toBeTruthy();
    });

    it('an unchanged form, or one that was saved, closes without asking', async () => {
      guarded();
      fireEvent.click(row('Alpha'));
      fireEvent.click(screen.getByRole('button', { name: 'Cancel' }));
      expect(screen.queryByRole('group', { name: 'Edit thing' })).toBeNull();
      fireEvent.click(row('Alpha'));
      type('x');
      fireEvent.click(screen.getByRole('button', { name: 'saved' }));
      expect(screen.queryByRole('group', { name: 'Edit thing' })).toBeNull();
      // Nothing is left holding changes, so the next open and close asks nothing.
      fireEvent.click(row('Beta'));
      fireEvent.click(screen.getByRole('button', { name: 'Cancel' }));
      expect(question()).toBeNull();
      expect(screen.queryByRole('group', { name: 'Edit thing' })).toBeNull();
    });
  });

  describe('on a phone, a form is a screen of its own', () => {
    afterEach(() => resetViewport());
    function onPhone(phone: boolean) {
      setPhone(phone);
      const registered: Array<SubScreen | null> = [];
      const p = props({
        renderForm: (_i, onDone, footer) => (
          <>
            <TypingForm footer={footer} />
            <button onClick={onDone}>saved</button>
          </>
        ),
      });
      const view = renderWithDataRouter(
        <LeaveGuardProvider>
          <SubScreenContext.Provider value={{ register: (s) => registered.push(s) }}>
            <CrudList<Item> {...p} />
          </SubScreenContext.Provider>
        </LeaveGuardProvider>,
      );
      return { registered, view };
    }
    const last = (r: Array<SubScreen | null>) => r[r.length - 1];

    it('the list steps aside and the top bar is named; its Back closes the form', async () => {
      const { registered } = onPhone(true);
      fireEvent.click(row('Alpha'));
      expect(screen.queryByRole('list', { name: 'Things' })).toBeNull();
      expect(screen.queryByRole('button', { name: 'New thing' })).toBeNull();
      expect(screen.getByRole('group', { name: 'Edit thing' })).toBeTruthy();
      expect(last(registered)?.title).toBe('Edit thing');
      act(() => last(registered)?.onBack());
      expect(screen.queryByRole('group', { name: 'Edit thing' })).toBeNull();
      expect(last(registered)).toBeNull();
      // Back from a new item names it New.
      fireEvent.click(screen.getByRole('button', { name: 'New thing' }));
      expect(last(registered)?.title).toBe('New thing');
    });

    it('Back with a changed form asks once', async () => {
      const { registered } = onPhone(true);
      fireEvent.click(row('Alpha'));
      fireEvent.change(screen.getByLabelText('name'), { target: { value: 'x' } });
      act(() => last(registered)?.onBack());
      expect(await screen.findAllByRole('dialog', { name: 'Discard your changes?' })).toHaveLength(
        1,
      );
    });

    it('a computer keeps the form under the list and registers nothing', () => {
      const { registered } = onPhone(false);
      fireEvent.click(row('Alpha'));
      expect(screen.getByRole('list', { name: 'Things' })).toBeTruthy();
      expect(registered.filter(Boolean)).toHaveLength(0);
    });
  });
});
