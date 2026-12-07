import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, screen, waitFor, within } from '@testing-library/react';
import { providersApi } from '../../../api/providers';
import { settingsKeys } from '../../../api/settings';
import { useToastStore } from '../../../components/ui/toast-store';
import { renderWithProviders } from '../../../test/render';
import { makeModel, makeProvider } from '../../../test/providers';
import { resetProviderWrites } from '../useProviderWrite';
import { ProvidersSection } from './ProvidersSection';

const KEY = 'sk-distinctive-key-9191';
const response = () => new Response(null) as never;

describe('ProvidersSection', () => {
  beforeEach(() => useToastStore.setState({ toasts: [] }));
  afterEach(() => {
    vi.restoreAllMocks();
    resetProviderWrites();
  });

  it('lists the providers with kind, state and key', async () => {
    vi.spyOn(providersApi, 'list').mockResolvedValue([
      makeProvider(),
      makeProvider({ id: 'p2', name: 'claude', kind: 'anthropic', enabled: false, has_key: false }),
    ]);
    renderWithProviders(<ProvidersSection />);
    expect(await screen.findByText('claude')).toBeTruthy();
    expect(screen.getByText('Anthropic')).toBeTruthy();
    expect(screen.getByText('OpenAI-compatible')).toBeTruthy();
    expect(screen.getByRole('switch', { name: 'Disabled' })).toBeTruthy();
    expect(screen.getByText(/No key/)).toBeTruthy();
    expect(screen.getByText(/Key set/)).toBeTruthy();
  });

  it('says so when there are no providers, and when the list fails', async () => {
    const list = vi.spyOn(providersApi, 'list').mockResolvedValue([]);
    const first = renderWithProviders(<ProvidersSection />);
    expect(await screen.findByText('No providers yet.')).toBeTruthy();
    first.unmount();
    list.mockRejectedValue(new Error('down'));
    renderWithProviders(<ProvidersSection />);
    expect(await screen.findByRole('alert')).toHaveTextContent('could not be listed');
  });

  it('New provider opens the form, a create refreshes the list, and the key is nowhere afterwards', async () => {
    const list = vi.spyOn(providersApi, 'list').mockResolvedValue([]);
    vi.spyOn(providersApi, 'create').mockResolvedValue(makeProvider({ id: 'new' }));
    vi.spyOn(providersApi, 'setKey').mockResolvedValue(response());
    const { container, client } = renderWithProviders(<ProvidersSection />);
    await screen.findByText('No providers yet.');
    fireEvent.click(screen.getByRole('button', { name: 'New provider' }));
    fireEvent.change(screen.getByLabelText(/^Name/), { target: { value: 'work' } });
    fireEvent.change(screen.getByLabelText(/^Address/), { target: { value: 'https://x.test/v1' } });
    fireEvent.change(screen.getByLabelText(/^Key/), { target: { value: KEY } });
    list.mockResolvedValue([makeProvider({ id: 'new', name: 'work' })]);
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    expect(await screen.findByText('work')).toBeTruthy();
    await waitFor(() => expect(screen.queryByRole('form')).toBeNull());
    expect(container.innerHTML).not.toContain(KEY);
    expect(
      useToastStore
        .getState()
        .toasts.map((t) => t.message)
        .join(' '),
    ).not.toContain(KEY);
    expect(
      JSON.stringify(
        client
          .getQueryCache()
          .getAll()
          .map((q) => q.state.data),
      ),
    ).not.toContain(KEY);
    expect(client.getMutationCache().getAll()).toHaveLength(0);
  });

  it('Edit opens the form for that provider; Save is off while the provider is busy', async () => {
    vi.spyOn(providersApi, 'list').mockResolvedValue([makeProvider()]);
    const update = vi.spyOn(providersApi, 'update').mockReturnValue(new Promise(() => undefined));
    renderWithProviders(<ProvidersSection />);
    fireEvent.click(await screen.findByRole('button', { name: /^Edit/ }));
    const form = screen.getByRole('form', { name: 'Edit openai' });
    expect(within(form).getByLabelText(/^Name/)).toHaveValue('openai');
    // An enable PATCH held open: Save goes off and sends nothing.
    fireEvent.click(screen.getByRole('switch'));
    await waitFor(() => expect(within(form).getByRole('button', { name: 'Save' })).toBeDisabled());
    fireEvent.change(within(form).getByLabelText(/^Name/), { target: { value: 'work' } });
    fireEvent.click(within(form).getByRole('button', { name: 'Save' }));
    expect(update).toHaveBeenCalledTimes(1);
  });

  it('a provider models expand', async () => {
    vi.spyOn(providersApi, 'list').mockResolvedValue([makeProvider({ models: [makeModel()] })]);
    renderWithProviders(<ProvidersSection />);
    fireEvent.click(await screen.findByRole('button', { name: /^Models \(1\)/ }));
    expect(await screen.findByLabelText('Context window for gpt-4o')).toBeTruthy();
  });

  it('every row write goes through the guard: the registry is read again even when the write fails', async () => {
    vi.spyOn(providersApi, 'list').mockResolvedValue([makeProvider()]);
    vi.spyOn(providersApi, 'refresh').mockRejectedValue(new Error('Provider not found.'));
    const { client } = renderWithProviders(<ProvidersSection />);
    const invalidate = vi.spyOn(client, 'invalidateQueries');
    fireEvent.click(await screen.findByRole('button', { name: /^Refresh/ }));
    expect(await screen.findByText('Provider not found.')).toBeTruthy();
    expect(invalidate).toHaveBeenCalledTimes(2);
  });

  it('the list query does not wait for the network', async () => {
    vi.spyOn(providersApi, 'list').mockResolvedValue([makeProvider()]);
    const { client } = renderWithProviders(<ProvidersSection />);
    await screen.findByText('openai');
    expect(
      client.getQueryCache().find({ queryKey: settingsKeys.providers })?.observers[0]?.options
        .networkMode,
    ).toBe('always');
  });
});
