import { afterEach, describe, expect, it, vi } from 'vitest';
import { useQuery } from '@tanstack/react-query';
import { fireEvent, screen, waitFor } from '@testing-library/react';
import { ApiError } from '../../api/client';
import { providersApi, type Provider } from '../../api/providers';
import { settingsKeys } from '../../api/settings';
import { renderWithProviders } from '../../test/render';
import { makeModel, makeProvider } from '../../test/providers';
import { ProviderRow } from './ProviderRow';
import { resetProviderWrites } from './useProviderWrite';

function deferred<T = void>() {
  let resolve!: (value: T) => void;
  let reject!: (error: unknown) => void;
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

function Host({ onEdit = () => undefined }: { onEdit?: () => void }) {
  const list = useQuery({ queryKey: settingsKeys.providers, queryFn: providersApi.list });
  const provider = list.data?.[0];
  return provider ? <ProviderRow provider={provider} onEdit={onEdit} /> : null;
}

function setup(providers: Provider[] = [makeProvider({ models: [makeModel()] })]) {
  const list = vi.spyOn(providersApi, 'list').mockResolvedValue(providers);
  return { list, view: renderWithProviders(<Host />) };
}

describe('ProviderRow', () => {
  afterEach(() => {
    vi.restoreAllMocks();
    resetProviderWrites();
  });

  it('shows the name, the kind, the enabled word and whether a key is set', async () => {
    setup([makeProvider({ has_key: false, enabled: false })]);
    expect(await screen.findByText('openai')).toBeTruthy();
    expect(screen.getByText('OpenAI-compatible')).toBeTruthy();
    expect(screen.getByRole('switch', { name: 'Disabled' })).toBeTruthy();
    expect(screen.getByText(/No key/)).toBeTruthy();
  });

  it('the switch sends enabled only, and holds until the list has been read again', async () => {
    const update = vi.spyOn(providersApi, 'update').mockResolvedValue(makeProvider());
    const { list } = setup();
    const held = deferred<Provider[]>();
    const sw = await screen.findByRole('switch', { name: 'Enabled' });
    list.mockImplementationOnce(() => held.promise);
    fireEvent.click(sw);
    await waitFor(() => expect(update).toHaveBeenCalledWith('p1', { enabled: false }));
    await waitFor(() => expect(screen.getByRole('switch')).toBeDisabled());
    for (const name of [/^Edit/, /^Test/, /^Refresh/]) {
      expect(screen.getByRole('button', { name })).toBeDisabled();
    }
    held.resolve([makeProvider({ enabled: false })]);
    await waitFor(() => expect(screen.getByRole('switch', { name: 'Disabled' })).toBeEnabled());
  });

  it('Test shows the message with the count, and the message of a failed test', async () => {
    const test = vi.spyOn(providersApi, 'test');
    setup();
    test.mockResolvedValueOnce({
      ok: true,
      message: 'openai accepted the request.',
      model_count: 3,
    });
    fireEvent.click(await screen.findByRole('button', { name: /^Test/ }));
    expect(await screen.findByText('openai accepted the request. 3 models found.')).toBeTruthy();
    test.mockResolvedValueOnce({
      ok: false,
      message: 'openai is unavailable right now.',
      retryable: true,
    });
    fireEvent.click(screen.getByRole('button', { name: /^Test/ }));
    expect(await screen.findByText('openai is unavailable right now.')).toBeTruthy();
    test.mockRejectedValueOnce(new ApiError(404, {}, 'Provider not found.'));
    fireEvent.click(screen.getByRole('button', { name: /^Test/ }));
    expect(await screen.findByText('Provider not found.')).toBeTruthy();
  });

  it('Refresh shows the summary and sends enable_new only when ticked', async () => {
    const refresh = vi.spyOn(providersApi, 'refresh').mockResolvedValue({
      ok: true,
      added: [1, 2, 3],
      updated: [1],
      unchanged: 0,
      missing: [1, 2],
      skipped: 0,
      models: [],
    });
    setup();
    fireEvent.click(await screen.findByRole('button', { name: /^Refresh/ }));
    expect(
      await screen.findByText('Added 3, updated 1, 2 not listed by the provider'),
    ).toBeTruthy();
    expect(refresh).toHaveBeenLastCalledWith('p1', false);
    await waitFor(() => expect(screen.getByRole('button', { name: /^Refresh/ })).toBeEnabled());
    fireEvent.click(screen.getByRole('checkbox', { name: 'Enable new models' }));
    fireEvent.click(screen.getByRole('button', { name: /^Refresh/ }));
    await waitFor(() => expect(refresh).toHaveBeenLastCalledWith('p1', true));
  });

  it('a failed refresh shows its message', async () => {
    vi.spyOn(providersApi, 'refresh').mockResolvedValue({
      ok: false,
      message: 'openai is unavailable right now.',
      retryable: true,
    });
    setup();
    fireEvent.click(await screen.findByRole('button', { name: /^Refresh/ }));
    expect(await screen.findByText('openai is unavailable right now.')).toBeTruthy();
  });

  it('a llama.cpp provider has Test but no Refresh', async () => {
    setup([makeProvider({ kind: 'llamacpp', name: 'llamacpp' })]);
    expect(await screen.findByRole('button', { name: /^Test/ })).toBeTruthy();
    expect(screen.queryByRole('button', { name: /^Refresh/ })).toBeNull();
  });

  it('there is no Delete button', async () => {
    setup();
    await screen.findByText('openai');
    expect(screen.queryByRole('button', { name: /delete/i })).toBeNull();
  });

  it('a good write clears the shown Test result', async () => {
    vi.spyOn(providersApi, 'test').mockResolvedValue({
      ok: true,
      message: 'Fine.',
      model_count: 1,
    });
    vi.spyOn(providersApi, 'update').mockResolvedValue(makeProvider());
    setup();
    fireEvent.click(await screen.findByRole('button', { name: /^Test/ }));
    await screen.findByText(/Fine\./);
    fireEvent.click(screen.getByRole('switch'));
    await waitFor(() => expect(screen.queryByText(/Fine\./)).toBeNull());
  });

  it('a failed write shows the server message and still refreshes the registry', async () => {
    vi.spyOn(providersApi, 'update').mockRejectedValue(
      new ApiError(404, {}, 'Provider not found.'),
    );
    const { view } = setup();
    const invalidate = vi.spyOn(view.client, 'invalidateQueries');
    fireEvent.click(await screen.findByRole('switch'));
    expect(await screen.findByText('Provider not found.')).toBeTruthy();
    const keys = invalidate.mock.calls.map((c) => c[0]?.queryKey);
    expect(keys).toContainEqual(settingsKeys.providers);
    expect(keys).toContainEqual(settingsKeys.models);
  });

  it('Test and Refresh are off while the provider is busy', async () => {
    const refresh = vi.spyOn(providersApi, 'refresh');
    setup();
    // Start a write through the row's own switch, held open.
    vi.spyOn(providersApi, 'update').mockReturnValue(new Promise(() => undefined));
    fireEvent.click(await screen.findByRole('switch'));
    await waitFor(() => expect(screen.getByRole('button', { name: /^Refresh/ })).toBeDisabled());
    expect(screen.getByRole('button', { name: /^Test/ })).toBeDisabled();
    expect(screen.getByRole('button', { name: /^Edit/ })).toBeDisabled();
    expect(screen.getByRole('button', { name: /^Models/ })).toBeDisabled();
    fireEvent.click(screen.getByRole('button', { name: /^Refresh/ }));
    expect(refresh).not.toHaveBeenCalled();
  });

  it('a failed refetch shows the error with Retry, and Retry releases the row', async () => {
    vi.spyOn(providersApi, 'update').mockResolvedValue(makeProvider());
    const { list } = setup();
    const sw = await screen.findByRole('switch');
    list.mockRejectedValueOnce(new Error('down'));
    fireEvent.click(sw);
    expect(await screen.findByText('The list could not be refreshed.')).toBeTruthy();
    expect(screen.getByRole('switch')).toBeDisabled();
    list.mockResolvedValue([makeProvider()]);
    fireEvent.click(screen.getByRole('button', { name: 'Retry' }));
    await waitFor(() => expect(screen.getByRole('switch')).toBeEnabled());
    expect(screen.queryByText('The list could not be refreshed.')).toBeNull();
  });

  it('the models expand and collapse', async () => {
    setup();
    const button = await screen.findByRole('button', { name: /^Models/ });
    expect(button).toHaveAttribute('aria-expanded', 'false');
    fireEvent.click(button);
    expect(await screen.findByLabelText('Context window for gpt-4o')).toBeTruthy();
    expect(button).toHaveAttribute('aria-expanded', 'true');
    fireEvent.click(button);
    expect(screen.queryByLabelText('Context window for gpt-4o')).toBeNull();
  });

  it('Edit calls back and clears the shown Test result', async () => {
    const onEdit = vi.fn();
    vi.spyOn(providersApi, 'list').mockResolvedValue([makeProvider()]);
    vi.spyOn(providersApi, 'test').mockResolvedValue({
      ok: true,
      message: 'Fine.',
      model_count: 1,
    });
    renderWithProviders(<Host onEdit={onEdit} />);
    fireEvent.click(await screen.findByRole('button', { name: /^Test/ }));
    await screen.findByText(/Fine\./);
    fireEvent.click(screen.getByRole('button', { name: /^Edit/ }));
    expect(onEdit).toHaveBeenCalled();
    expect(screen.queryByText(/Fine\./)).toBeNull();
  });
});
