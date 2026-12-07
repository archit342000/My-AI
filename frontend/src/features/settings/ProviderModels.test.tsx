import { afterEach, describe, expect, it, vi } from 'vitest';
import { useQuery } from '@tanstack/react-query';
import { act, fireEvent, screen, waitFor, within } from '@testing-library/react';
import { ApiError } from '../../api/client';
import { providersApi, type Provider } from '../../api/providers';
import { settingsKeys } from '../../api/settings';
import { renderWithProviders } from '../../test/render';
import { makeModel, makeProvider } from '../../test/providers';
import { ProviderModels } from './ProviderModels';
import { resetProviderWrites, useProviderWrite } from './useProviderWrite';

function deferred<T = void>() {
  let resolve!: (value: T) => void;
  let reject!: (error: unknown) => void;
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

function Host() {
  const list = useQuery({ queryKey: settingsKeys.providers, queryFn: providersApi.list });
  const writer = useProviderWrite();
  const provider = list.data?.find((p) => p.id === 'p1');
  return (
    <>
      {provider ? <ProviderModels provider={provider} /> : null}
      <button
        type="button"
        onClick={() => void writer.run('p1', () => new Promise(() => undefined))}
      >
        hold provider
      </button>
    </>
  );
}

const embeddingModel = makeModel({
  model_id: 'text-embedding-3',
  context_window: null,
  capabilities: { vision: false, tools: false, thinking: false, embedding: true },
  enabled: false,
});

function setup(models = [makeModel(), embeddingModel]) {
  let current: Provider[] = [makeProvider({ models })];
  const list = vi.spyOn(providersApi, 'list').mockImplementation(async () => current);
  const update = vi.spyOn(providersApi, 'updateModel').mockResolvedValue(makeModel());
  const view = renderWithProviders(<Host />);
  return {
    list,
    update,
    view,
    set: (next: Provider[]) => (current = next),
  };
}

describe('ProviderModels', () => {
  afterEach(() => {
    vi.restoreAllMocks();
    resetProviderWrites();
  });

  it('lists every model, a disabled one included', async () => {
    setup();
    expect(await screen.findByLabelText('Context window for gpt-4o')).toBeTruthy();
    expect(screen.getByLabelText('Context window for text-embedding-3')).toBeTruthy();
  });

  it('a window edited on blur sends the number, an emptied box sends null', async () => {
    const { update } = setup();
    const box = await screen.findByLabelText('Context window for gpt-4o');
    fireEvent.change(box, { target: { value: '200000' } });
    fireEvent.blur(box);
    await waitFor(() =>
      expect(update).toHaveBeenCalledWith('p1', 'gpt-4o', { context_window: 200000 }),
    );
    await waitFor(() => expect(box).toBeEnabled());
    fireEvent.change(box, { target: { value: '' } });
    fireEvent.blur(box);
    await waitFor(() =>
      expect(update).toHaveBeenLastCalledWith('p1', 'gpt-4o', { context_window: null }),
    );
  });

  it('Enter saves once, not twice', async () => {
    const { update } = setup();
    const box = await screen.findByLabelText('Context window for gpt-4o');
    box.focus();
    fireEvent.change(box, { target: { value: '9000' } });
    fireEvent.keyDown(box, { key: 'Enter' });
    await waitFor(() => expect(update).toHaveBeenCalled());
    expect(box).not.toHaveFocus();
    expect(update).toHaveBeenCalledTimes(1);
  });

  it('an invalid value sends nothing and shows the error', async () => {
    const { update } = setup();
    const box = await screen.findByLabelText('Context window for gpt-4o');
    fireEvent.change(box, { target: { value: '12.5' } });
    fireEvent.blur(box);
    expect(await screen.findByRole('alert')).toHaveTextContent('whole number');
    expect(update).not.toHaveBeenCalled();
  });

  it('a blur with no change sends nothing', async () => {
    const { update } = setup();
    const box = await screen.findByLabelText('Context window for gpt-4o');
    fireEvent.blur(box);
    await Promise.resolve();
    expect(update).not.toHaveBeenCalled();
  });

  it('a capability checkbox sends the whole capabilities object with one flag changed', async () => {
    const { update } = setup();
    const row = (await screen.findByRole('listitem', { name: 'text-embedding-3' })) as HTMLElement;
    fireEvent.click(within(row).getByRole('checkbox', { name: 'Vision' }));
    await waitFor(() =>
      expect(update).toHaveBeenCalledWith('p1', 'text-embedding-3', {
        capabilities: { vision: true, tools: false, thinking: false, embedding: true },
      }),
    );
  });

  it('the enable switch sends enabled', async () => {
    const { update } = setup();
    const row = (await screen.findByRole('listitem', { name: 'text-embedding-3' })) as HTMLElement;
    fireEvent.click(within(row).getByRole('switch'));
    await waitFor(() =>
      expect(update).toHaveBeenCalledWith('p1', 'text-embedding-3', { enabled: true }),
    );
  });

  it('holds every control until the list is read again, then the next flag starts from the new object', async () => {
    const first = deferred<Provider[]>();
    const { update, list, set } = setup();
    const row = (await screen.findByRole('listitem', { name: 'gpt-4o' })) as HTMLElement;
    // After the write, the server holds thinking: true.
    set([
      makeProvider({
        models: [
          makeModel({ capabilities: { vision: true, tools: true, thinking: true } }),
          embeddingModel,
        ],
      }),
    ]);
    list.mockImplementationOnce(() => first.promise);
    fireEvent.click(within(row).getByRole('checkbox', { name: 'Thinking' }));
    await waitFor(() => expect(update).toHaveBeenCalledTimes(1));
    await waitFor(() =>
      expect(within(row).getByRole('checkbox', { name: 'Vision' })).toBeDisabled(),
    );
    for (const c of within(row).getAllByRole('checkbox')) expect(c).toBeDisabled();
    expect(within(row).getByRole('switch')).toBeDisabled();
    expect(within(row).getByLabelText('Context window for gpt-4o')).toBeDisabled();
    fireEvent.click(within(row).getByRole('checkbox', { name: 'Vision' }));
    expect(update).toHaveBeenCalledTimes(1);
    first.resolve([
      makeProvider({
        models: [
          makeModel({ capabilities: { vision: true, tools: true, thinking: true } }),
          embeddingModel,
        ],
      }),
    ]);
    await waitFor(() =>
      expect(within(row).getByRole('checkbox', { name: 'Vision' })).toBeEnabled(),
    );
    fireEvent.click(within(row).getByRole('checkbox', { name: 'Vision' }));
    await waitFor(() => expect(update).toHaveBeenCalledTimes(2));
    expect(update).toHaveBeenLastCalledWith('p1', 'gpt-4o', {
      capabilities: { vision: false, tools: true, thinking: true },
    });
  });

  it('a failed refetch leaves the controls off', async () => {
    const { update, list } = setup();
    const row = (await screen.findByRole('listitem', { name: 'gpt-4o' })) as HTMLElement;
    list.mockRejectedValue(new Error('down'));
    fireEvent.click(within(row).getByRole('checkbox', { name: 'Thinking' }));
    await waitFor(() => expect(update).toHaveBeenCalledTimes(1));
    await waitFor(() => expect(list).toHaveBeenCalledTimes(2));
    await act(async () => new Promise((r) => setTimeout(r, 50)));
    expect(within(row).getByRole('checkbox', { name: 'Vision' })).toBeDisabled();
    // The provider's own Retry line (ProviderRow) shows the failed re-read, not the model rows.
    expect(screen.queryByRole('alert')).toBeNull();
  });

  it('every control is off while another write of the provider runs', async () => {
    const { update } = setup();
    const row = (await screen.findByRole('listitem', { name: 'gpt-4o' })) as HTMLElement;
    fireEvent.click(screen.getByRole('button', { name: 'hold provider' }));
    await waitFor(() => expect(within(row).getByRole('switch')).toBeDisabled());
    expect(within(row).getByLabelText('Context window for gpt-4o')).toBeDisabled();
    fireEvent.click(within(row).getByRole('switch'));
    expect(update).not.toHaveBeenCalled();
  });

  it('a model with no capabilities renders and can be edited', async () => {
    const { update } = setup([makeModel({ model_id: 'bare', capabilities: null })]);
    const row = (await screen.findByRole('listitem', { name: 'bare' })) as HTMLElement;
    fireEvent.click(within(row).getByRole('checkbox', { name: 'Tools' }));
    await waitFor(() =>
      expect(update).toHaveBeenCalledWith('p1', 'bare', { capabilities: { tools: true } }),
    );
  });

  it('every write, good or failed, refreshes the providers and the models', async () => {
    const { update, view } = setup();
    const invalidate = vi.spyOn(view.client, 'invalidateQueries');
    const row = (await screen.findByRole('listitem', { name: 'gpt-4o' })) as HTMLElement;
    update.mockRejectedValueOnce(new ApiError(400, {}, 'Invalid provider settings.'));
    fireEvent.click(within(row).getByRole('checkbox', { name: 'Thinking' }));
    await waitFor(() => expect(invalidate).toHaveBeenCalledTimes(2));
    const keys = invalidate.mock.calls.map((c) => c[0]?.queryKey);
    expect(keys).toContainEqual(settingsKeys.providers);
    expect(keys).toContainEqual(settingsKeys.models);
  });

  it('a failed write shows the message and puts the old window back', async () => {
    const { update } = setup();
    update.mockRejectedValue(new ApiError(400, {}, 'Invalid provider settings.'));
    const box = (await screen.findByLabelText('Context window for gpt-4o')) as HTMLInputElement;
    fireEvent.change(box, { target: { value: '5' } });
    fireEvent.blur(box);
    expect(await screen.findByRole('alert')).toHaveTextContent('Invalid provider settings.');
    await waitFor(() => expect(box.value).toBe('128000'));
  });

  it('a good write whose list re-read fails keeps the typed window and shows no row error', async () => {
    const { update, list } = setup();
    const box = (await screen.findByLabelText('Context window for gpt-4o')) as HTMLInputElement;
    list.mockRejectedValue(new Error('down'));
    fireEvent.change(box, { target: { value: '5000' } });
    fireEvent.blur(box);
    await waitFor(() => expect(update).toHaveBeenCalledTimes(1));
    await waitFor(() => expect(list).toHaveBeenCalledTimes(2));
    await act(async () => new Promise((r) => setTimeout(r, 50)));
    expect(box.value).toBe('5000');
    expect(screen.queryByRole('alert')).toBeNull();
  });

  it('a model that is no longer in the stored list says so and sends nothing', async () => {
    const update = vi.spyOn(providersApi, 'updateModel');
    renderWithProviders(<ProviderModels provider={makeProvider({ models: [makeModel()] })} />);
    fireEvent.click(await screen.findByRole('checkbox', { name: 'Vision' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('no longer listed');
    expect(update).not.toHaveBeenCalled();
  });
});
