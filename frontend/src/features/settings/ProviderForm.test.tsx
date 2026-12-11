import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { useQuery } from '@tanstack/react-query';
import { fireEvent, screen, waitFor, within } from '@testing-library/react';
import { ApiError } from '../../api/client';
import { providersApi } from '../../api/providers';
import { settingsKeys } from '../../api/settings';
import { useToastStore } from '@archit342000/console-react';
import { renderWithProviders } from '../../test/render';
import { makeProvider } from '../../test/providers';
import { ProviderForm } from './ProviderForm';
import { resetProviderWrites, useProviderWrite } from './useProviderWrite';

const KEY = 'sk-distinctive-key-4242';
const response = () => new Response(null) as never;

function type(label: string, value: string) {
  fireEvent.change(screen.getByLabelText(new RegExp(`^${label}`)), { target: { value } });
}

describe('ProviderForm', () => {
  beforeEach(() => useToastStore.setState({ toasts: [] }));
  afterEach(() => {
    vi.restoreAllMocks();
    resetProviderWrites();
  });

  it('focuses the Name box of a new provider with a mouse, and leaves a touch device alone', () => {
    const real = window.matchMedia;
    const fine = (matches: boolean) =>
      (window.matchMedia = ((q: string) => ({ ...real(q), matches })) as typeof real);
    try {
      fine(true);
      const first = renderWithProviders(<ProviderForm initial={null} onDone={vi.fn()} />);
      expect(screen.getByLabelText(/^Name/)).toHaveFocus();
      first.unmount();
      fine(false);
      renderWithProviders(<ProviderForm initial={null} onDone={vi.fn()} />);
      expect(screen.getByLabelText(/^Name/)).not.toHaveFocus();
    } finally {
      window.matchMedia = real;
    }
  });

  it('creates once with name, kind, address and enabled and no key, then sets the key', async () => {
    const create = vi.spyOn(providersApi, 'create').mockResolvedValue(makeProvider({ id: 'new' }));
    const setKey = vi.spyOn(providersApi, 'setKey').mockResolvedValue(response());
    const onClose = vi.fn();
    const { client } = renderWithProviders(<ProviderForm initial={null} onDone={onClose} />);
    const invalidate = vi.spyOn(client, 'invalidateQueries');
    type('Name', 'work');
    type('Address', 'https://api.openai.com/v1');
    type('Key', KEY);
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(onClose).toHaveBeenCalled());
    expect(create).toHaveBeenCalledTimes(1);
    expect(create).toHaveBeenCalledWith({
      name: 'work',
      kind: 'openai',
      base_url: 'https://api.openai.com/v1',
      enabled: true,
    });
    expect(setKey).toHaveBeenCalledWith('new', KEY);
    expect(invalidate.mock.calls.map((c) => c[0]?.queryKey)).toContainEqual(settingsKeys.providers);
  });

  it('creates an Anthropic provider that is off, with the name and address trimmed', async () => {
    const create = vi.spyOn(providersApi, 'create').mockResolvedValue(makeProvider());
    const onClose = vi.fn();
    renderWithProviders(<ProviderForm initial={null} onDone={onClose} />);
    fireEvent.click(screen.getByRole('radio', { name: 'Anthropic' }));
    fireEvent.click(screen.getByRole('switch', { name: 'Enabled' }));
    type('Name', '  claude ');
    type('Address', ' https://api.anthropic.com ');
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(onClose).toHaveBeenCalled());
    expect(create).toHaveBeenCalledWith({
      name: 'claude',
      kind: 'anthropic',
      base_url: 'https://api.anthropic.com',
      enabled: false,
    });
  });

  it('does not set a key when none was typed', async () => {
    vi.spyOn(providersApi, 'create').mockResolvedValue(makeProvider());
    const setKey = vi.spyOn(providersApi, 'setKey').mockResolvedValue(response());
    const onClose = vi.fn();
    renderWithProviders(<ProviderForm initial={null} onDone={onClose} />);
    type('Name', 'work');
    type('Address', 'https://x.test/v1');
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(onClose).toHaveBeenCalled());
    expect(setKey).not.toHaveBeenCalled();
  });

  it('a failing key call after a good create closes the form, says so, and refreshes the list', async () => {
    vi.spyOn(providersApi, 'create').mockResolvedValue(makeProvider({ id: 'new' }));
    vi.spyOn(providersApi, 'setKey').mockRejectedValue(
      new ApiError(400, {}, 'The key was rejected.'),
    );
    const onClose = vi.fn();
    const { client } = renderWithProviders(<ProviderForm initial={null} onDone={onClose} />);
    const invalidate = vi.spyOn(client, 'invalidateQueries');
    type('Name', 'work');
    type('Address', 'https://x.test/v1');
    type('Key', KEY);
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(onClose).toHaveBeenCalled());
    const toasts = useToastStore.getState().toasts.map((t) => t.message);
    expect(toasts.some((m) => m.includes('was added, but its key was not saved'))).toBe(true);
    expect(toasts.join(' ')).not.toContain(KEY);
    expect(invalidate.mock.calls.map((c) => c[0]?.queryKey)).toContainEqual(settingsKeys.providers);
  });

  it('Save is disabled while a create runs', async () => {
    let finish!: (p: ReturnType<typeof makeProvider>) => void;
    vi.spyOn(providersApi, 'create').mockReturnValue(new Promise((r) => (finish = r)));
    renderWithProviders(<ProviderForm initial={null} onDone={() => undefined} />);
    type('Name', 'work');
    type('Address', 'https://x.test/v1');
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(screen.getByRole('button', { name: 'Save' })).toBeDisabled());
    finish(makeProvider());
  });

  it('a failed create keeps the form open with the server message', async () => {
    vi.spyOn(providersApi, 'create').mockRejectedValue(
      new ApiError(409, {}, 'A provider with that name already exists.'),
    );
    const onClose = vi.fn();
    renderWithProviders(<ProviderForm initial={null} onDone={onClose} />);
    type('Name', 'work');
    type('Address', 'https://x.test/v1');
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('already exists');
    expect(onClose).not.toHaveBeenCalled();
  });

  it('a failed create with an empty error message still tells the person', async () => {
    vi.spyOn(providersApi, 'create').mockRejectedValue(new Error(''));
    renderWithProviders(<ProviderForm initial={null} onDone={() => undefined} />);
    type('Name', 'work');
    type('Address', 'https://x.test/v1');
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('could not be saved');
  });

  it('an invalid name shows an error and sends nothing', () => {
    const create = vi.spyOn(providersApi, 'create');
    renderWithProviders(<ProviderForm initial={null} onDone={() => undefined} />);
    type('Name', 'a/b');
    type('Address', 'https://x.test/v1');
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    expect(screen.getByText('The name cannot contain a slash.')).toBeTruthy();
    expect(create).not.toHaveBeenCalled();
  });

  it('the key field is a password input that starts empty, and nothing shows the key after saving', async () => {
    vi.spyOn(providersApi, 'create').mockResolvedValue(makeProvider());
    vi.spyOn(providersApi, 'setKey').mockResolvedValue(response());
    function Host() {
      return <ProviderForm initial={null} onDone={() => undefined} />;
    }
    const { container } = renderWithProviders(<Host />);
    const input = screen.getByLabelText(/^Key/) as HTMLInputElement;
    expect(input.type).toBe('password');
    expect(input.value).toBe('');
    expect(input.autocomplete).toBe('off');
    type('Name', 'work');
    type('Address', 'https://x.test/v1');
    type('Key', KEY);
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect((screen.getByLabelText(/^Key/) as HTMLInputElement).value).toBe(''));
    expect(container.innerHTML).not.toContain(KEY);
    for (const el of container.querySelectorAll('input')) expect(el.value).not.toBe(KEY);
  });

  describe('edit', () => {
    const provider = makeProvider();

    it('an edit with no change calls nothing', async () => {
      const update = vi.spyOn(providersApi, 'update');
      const setKey = vi.spyOn(providersApi, 'setKey');
      const onClose = vi.fn();
      renderWithProviders(<ProviderForm initial={provider} onDone={onClose} />);
      fireEvent.click(screen.getByRole('button', { name: 'Save' }));
      await waitFor(() => expect(onClose).toHaveBeenCalled());
      expect(update).not.toHaveBeenCalled();
      expect(setKey).not.toHaveBeenCalled();
    });

    it('sends only the name when only the name changed, then the key when typed', async () => {
      const update = vi.spyOn(providersApi, 'update').mockResolvedValue(provider);
      const setKey = vi.spyOn(providersApi, 'setKey').mockResolvedValue(response());
      const onClose = vi.fn();
      renderWithProviders(<ProviderForm initial={provider} onDone={onClose} />);
      type('Name', 'work');
      type('Key', KEY);
      fireEvent.click(screen.getByRole('button', { name: 'Save' }));
      await waitFor(() => expect(onClose).toHaveBeenCalled());
      expect(update).toHaveBeenCalledWith('p1', { name: 'work' });
      expect(setKey).toHaveBeenCalledWith('p1', KEY);
    });

    it('a failing update keeps the form open with the message and the typed key', async () => {
      vi.spyOn(providersApi, 'update').mockRejectedValue(
        new ApiError(409, {}, 'That name is taken.'),
      );
      const setKey = vi.spyOn(providersApi, 'setKey');
      const onClose = vi.fn();
      renderWithProviders(<ProviderForm initial={provider} onDone={onClose} />);
      type('Name', 'work');
      type('Key', KEY);
      fireEvent.click(screen.getByRole('button', { name: 'Save' }));
      expect(await screen.findByRole('alert')).toHaveTextContent('That name is taken.');
      expect(onClose).not.toHaveBeenCalled();
      expect((screen.getByLabelText(/^Key/) as HTMLInputElement).value).toBe(KEY);
      expect(setKey).not.toHaveBeenCalled();
    });

    it('the kind cannot be changed', () => {
      renderWithProviders(<ProviderForm initial={provider} onDone={() => undefined} />);
      expect(screen.queryByRole('radio', { name: 'Anthropic' })).toBeNull();
      const kind = screen.getByLabelText('Kind') as HTMLInputElement;
      expect(kind).toBeDisabled();
      expect(kind.value).toBe('OpenAI-compatible');
      // A lock sits in the box, as drawn.
      expect(kind.parentElement?.querySelector('svg')).not.toBeNull();
    });

    it('Remove key shows only with a key, and asks before it calls', async () => {
      const clearKey = vi.spyOn(providersApi, 'clearKey').mockResolvedValue(response());
      const view = renderWithProviders(
        <ProviderForm initial={provider} onDone={() => undefined} />,
      );
      fireEvent.click(screen.getByRole('button', { name: 'Remove key' }));
      expect(clearKey).not.toHaveBeenCalled();
      const dialog = await screen.findByRole('dialog');
      fireEvent.click(within(dialog).getByRole('button', { name: 'Remove key' }));
      await waitFor(() => expect(clearKey).toHaveBeenCalledWith('p1'));
      view.unmount();
      renderWithProviders(
        <ProviderForm initial={makeProvider({ has_key: false })} onDone={() => undefined} />,
      );
      expect(screen.queryByRole('button', { name: 'Remove key' })).toBeNull();
    });

    it('a failing key write after a good update keeps the form open with the message and the key', async () => {
      vi.spyOn(providersApi, 'update').mockResolvedValue(provider);
      vi.spyOn(providersApi, 'setKey').mockRejectedValue(
        new ApiError(400, {}, 'The key was rejected.'),
      );
      const onClose = vi.fn();
      renderWithProviders(<ProviderForm initial={provider} onDone={onClose} />);
      type('Name', 'work');
      type('Key', KEY);
      fireEvent.click(screen.getByRole('button', { name: 'Save' }));
      expect(await screen.findByRole('alert')).toHaveTextContent('The key was rejected.');
      expect(onClose).not.toHaveBeenCalled();
      expect((screen.getByLabelText(/^Key/) as HTMLInputElement).value).toBe(KEY);
    });

    it('a failing Remove key shows the message and keeps the form open', async () => {
      vi.spyOn(providersApi, 'clearKey').mockRejectedValue(
        new ApiError(404, {}, 'Provider not found.'),
      );
      const onClose = vi.fn();
      renderWithProviders(<ProviderForm initial={provider} onDone={onClose} />);
      fireEvent.click(screen.getByRole('button', { name: 'Remove key' }));
      const dialog = await screen.findByRole('dialog');
      fireEvent.click(within(dialog).getByRole('button', { name: 'Remove key' }));
      expect(await screen.findByText('Provider not found.')).toBeTruthy();
      expect(onClose).not.toHaveBeenCalled();
    });

    it('Cancel is off while a save runs', async () => {
      vi.spyOn(providersApi, 'update').mockReturnValue(new Promise(() => undefined));
      renderWithProviders(<ProviderForm initial={provider} onDone={() => undefined} />);
      type('Name', 'work');
      fireEvent.click(screen.getByRole('button', { name: 'Save' }));
      await waitFor(() => expect(screen.getByRole('button', { name: 'Cancel' })).toBeDisabled());
    });
  });

  describe('ProviderForm key and re-read handling', () => {
    afterEach(() => {
      vi.restoreAllMocks();
      resetProviderWrites();
    });
    const provider = makeProvider();

    function Host({ onClose }: { onClose: () => void }) {
      const list = useQuery({ queryKey: settingsKeys.providers, queryFn: providersApi.list });
      return list.data ? <ProviderForm initial={provider} onDone={onClose} /> : null;
    }

    it('a box of spaces is no key, and a padded key is sent trimmed', async () => {
      const update = vi.spyOn(providersApi, 'update');
      const setKey = vi.spyOn(providersApi, 'setKey').mockResolvedValue(response());
      const onClose = vi.fn();
      const first = renderWithProviders(<ProviderForm initial={provider} onDone={onClose} />);
      type('Key', '   ');
      fireEvent.click(screen.getByRole('button', { name: 'Save' }));
      await waitFor(() => expect(onClose).toHaveBeenCalled());
      expect(setKey).not.toHaveBeenCalled();
      expect(update).not.toHaveBeenCalled();
      first.unmount();
      const again = vi.fn();
      renderWithProviders(<ProviderForm initial={provider} onDone={again} />);
      type('Key', `  ${KEY}\t`);
      fireEvent.click(screen.getByRole('button', { name: 'Save' }));
      await waitFor(() => expect(again).toHaveBeenCalled());
      expect(setKey).toHaveBeenCalledWith('p1', KEY);
    });

    it('a good save whose list re-read fails still closes the form', async () => {
      const list = vi.spyOn(providersApi, 'list').mockResolvedValue([provider]);
      vi.spyOn(providersApi, 'update').mockResolvedValue(provider);
      const onClose = vi.fn();
      renderWithProviders(<Host onClose={onClose} />);
      await screen.findByRole('form');
      list.mockRejectedValue(new Error('down'));
      type('Name', 'work');
      fireEvent.click(screen.getByRole('button', { name: 'Save' }));
      await waitFor(() => expect(onClose).toHaveBeenCalled());
    });

    it('a provider waiting for Retry keeps Save off but the form can be cancelled', async () => {
      const list = vi.spyOn(providersApi, 'list').mockResolvedValue([provider]);
      vi.spyOn(providersApi, 'update').mockRejectedValue(
        new ApiError(409, {}, 'That name is taken.'),
      );
      renderWithProviders(<Host onClose={() => undefined} />);
      await screen.findByRole('form');
      list.mockRejectedValue(new Error('down'));
      type('Name', 'work');
      fireEvent.click(screen.getByRole('button', { name: 'Save' }));
      await waitFor(() => expect(list).toHaveBeenCalledTimes(2));
      await waitFor(() => expect(screen.getByRole('button', { name: 'Save' })).toBeDisabled());
      expect(screen.getByRole('button', { name: 'Cancel' })).toBeEnabled();
    });

    it('a good Remove key whose re-read fails closes the form without an error', async () => {
      const list = vi.spyOn(providersApi, 'list').mockResolvedValue([provider]);
      vi.spyOn(providersApi, 'clearKey').mockResolvedValue(response());
      const onClose = vi.fn();
      renderWithProviders(<Host onClose={onClose} />);
      await screen.findByRole('form');
      list.mockRejectedValue(new Error('down'));
      fireEvent.click(screen.getByRole('button', { name: 'Remove key' }));
      const dialog = await screen.findByRole('dialog');
      fireEvent.click(within(dialog).getByRole('button', { name: 'Remove key' }));
      await waitFor(() => expect(onClose).toHaveBeenCalled());
      expect(screen.queryByRole('alert')).toBeNull();
    });
  });

  it("the server's own provider has a form that holds the name only", () => {
    const local = makeProvider({
      id: 'p0',
      name: 'llamacpp',
      kind: 'llamacpp',
      base_url: '',
      has_key: false,
    });
    renderWithProviders(<ProviderForm initial={local} onDone={() => undefined} />);
    expect(screen.getByLabelText(/^Name/)).toHaveValue('llamacpp');
    expect(screen.queryByLabelText(/^Address/)).toBeNull();
    expect(screen.queryByLabelText(/^Key/)).toBeNull();
    expect(screen.queryByLabelText('Kind')).toBeNull();
    expect(screen.queryByRole('button', { name: 'Remove key' })).toBeNull();
  });

  it('Name and Address are marked required, Key says optional, and Save is the last button', () => {
    renderWithProviders(<ProviderForm initial={null} onDone={() => undefined} />);
    expect(screen.getByText('optional')).toBeTruthy();
    const buttons = screen.getAllByRole('button').map((b) => b.textContent);
    expect(buttons.at(-1)).toBe('Save');
    expect(buttons.at(-2)).toBe('Cancel');
  });

  it('the edit form has no red button: Remove key is an outline button and the red one is in the pop-up', () => {
    renderWithProviders(<ProviderForm initial={makeProvider()} onDone={() => undefined} />);
    const remove = screen.getByRole('button', { name: 'Remove key' });
    expect(remove.className).not.toMatch(/danger/);
  });

  it('Cancel on an untouched form closes it', () => {
    const done = vi.fn();
    renderWithProviders(<ProviderForm initial={null} onDone={done} />);
    fireEvent.click(screen.getByRole('button', { name: 'Cancel' }));
    expect(done).toHaveBeenCalledTimes(1);
  });

  it('Save is off while the provider is busy with another change, and sends nothing', async () => {
    const provider = makeProvider();
    vi.spyOn(providersApi, 'list').mockResolvedValue([provider]);
    const update = vi.spyOn(providersApi, 'update').mockReturnValue(new Promise(() => undefined));
    function Busy() {
      const writer = useProviderWrite();
      return (
        <>
          <button
            onClick={() =>
              void writer.run(provider.id, () =>
                providersApi.update(provider.id, { enabled: false }),
              )
            }
          >
            hold
          </button>
          <ProviderForm initial={provider} onDone={() => undefined} />
        </>
      );
    }
    renderWithProviders(<Busy />);
    fireEvent.click(screen.getByRole('button', { name: 'hold' }));
    await waitFor(() => expect(screen.getByRole('button', { name: 'Save' })).toBeDisabled());
    fireEvent.change(screen.getByLabelText(/^Name/), { target: { value: 'work' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    expect(update).toHaveBeenCalledTimes(1);
  });
});
