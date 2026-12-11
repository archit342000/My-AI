import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, fireEvent, screen, waitFor, within } from '@testing-library/react';
import { ApiError } from '../../../api/client';
import { modelsApi } from '../../../api/settings';
import { useToastStore } from '@archit342000/console-react';
import { renderWithProviders } from '../../../test/render';
import { ModelsSection } from './ModelsSection';

const models = [
  { id: 'A', status: { value: 'loaded' } },
  { id: 'B', status: { value: 'unloaded' } },
];
const toasts = () => useToastStore.getState().toasts.map((t) => t.message);

describe('ModelsSection', () => {
  beforeEach(() => useToastStore.setState({ toasts: [] }));
  afterEach(() => {
    vi.restoreAllMocks();
    vi.useRealTimers();
  });

  it('lists models with their state and offers Unload for a loaded one, Load for the others', async () => {
    vi.spyOn(modelsApi, 'list').mockResolvedValue(models);
    renderWithProviders(<ModelsSection />);
    expect(await screen.findByText('Loaded')).toBeTruthy();
    expect(screen.getByText('Not loaded')).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Unload' })).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Load' })).toBeTruthy();
  });

  it('a model without a status says so and offers Load', async () => {
    vi.spyOn(modelsApi, 'list').mockResolvedValue([{ id: 'C' }] as never);
    renderWithProviders(<ModelsSection />);
    expect(await screen.findByText('Status unknown')).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Load' })).toBeTruthy();
  });

  it('Load holds the whole screen until the model reports loaded, then says it is ready', async () => {
    const list = vi.spyOn(modelsApi, 'list').mockResolvedValue(models);
    const load = vi.spyOn(modelsApi, 'load').mockResolvedValue(new Response(null) as never);
    const { client } = renderWithProviders(<ModelsSection />);
    fireEvent.click(await screen.findByRole('button', { name: 'Load' }));
    const hold = await screen.findByRole('alertdialog', { name: 'Switching models' });
    expect(hold).toHaveTextContent('loading B');
    await waitFor(() => expect(load).toHaveBeenCalledWith('B'));
    list.mockResolvedValue([
      { id: 'A', status: { value: 'unloaded' } },
      { id: 'B', status: { value: 'loaded' } },
    ]);
    await client.invalidateQueries({ queryKey: ['models'] });
    await waitFor(() => expect(screen.queryByRole('alertdialog')).toBeNull());
    expect(toasts()).toContain('B is ready');
  });

  it('a load that fails ends the wait and says why', async () => {
    vi.spyOn(modelsApi, 'list').mockResolvedValue(models);
    vi.spyOn(modelsApi, 'load').mockRejectedValue(new ApiError(500, {}, 'out of memory'));
    renderWithProviders(<ModelsSection />);
    fireEvent.click(await screen.findByRole('button', { name: 'Load' }));
    await waitFor(() => expect(toasts()).toContain('out of memory'));
    expect(screen.queryByRole('alertdialog')).toBeNull();
  });

  it('the wait gives up after three minutes and says the load carries on', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    vi.spyOn(modelsApi, 'list').mockResolvedValue(models);
    vi.spyOn(modelsApi, 'load').mockResolvedValue(new Response(null) as never);
    renderWithProviders(<ModelsSection />);
    fireEvent.click(await screen.findByRole('button', { name: 'Load' }));
    await screen.findByRole('alertdialog', { name: 'Switching models' });
    await act(() => vi.advanceTimersByTimeAsync(180_000));
    expect(screen.queryByRole('alertdialog')).toBeNull();
    expect(toasts().some((m) => m.startsWith('B is still loading'))).toBe(true);
  });

  it('Unload calls the API for the loaded model', async () => {
    vi.spyOn(modelsApi, 'list').mockResolvedValue(models);
    const unload = vi.spyOn(modelsApi, 'unload').mockResolvedValue(new Response(null) as never);
    renderWithProviders(<ModelsSection />);
    fireEvent.click(await screen.findByRole('button', { name: 'Unload' }));
    await waitFor(() => expect(unload).toHaveBeenCalledWith('A'));
  });

  it('the search is always there, and narrows the list', async () => {
    vi.spyOn(modelsApi, 'list').mockResolvedValue(
      ['alpha', 'beta', 'gamma', 'delta', 'epsilon', 'zeta'].map((id) => ({ id })) as never,
    );
    renderWithProviders(<ModelsSection />);
    fireEvent.change(await screen.findByLabelText('Search models or providers'), {
      target: { value: 'ET' },
    });
    expect(screen.getByText('beta')).toBeTruthy();
    expect(screen.getByText('zeta')).toBeTruthy();
    expect(screen.queryByText('alpha')).toBeNull();
    fireEvent.change(screen.getByLabelText('Search models or providers'), {
      target: { value: 'nothing' },
    });
    expect(screen.getByText('Nothing matches.')).toBeTruthy();
  });

  it('says so when the models cannot be listed', async () => {
    vi.spyOn(modelsApi, 'list').mockRejectedValue(new Error('down'));
    renderWithProviders(<ModelsSection />);
    expect(await screen.findByRole('alert')).toHaveTextContent('could not be listed');
  });

  it('holds the speed test, with Run off until a model is chosen', async () => {
    vi.spyOn(modelsApi, 'list').mockResolvedValue(models);
    renderWithProviders(<ModelsSection />);
    await screen.findByText('Loaded');
    // Closed, the panel stays mounted (a running test must survive closing it) but is hidden.
    expect(screen.queryByRole('button', { name: 'Run' })).toBeNull();
    expect(document.getElementById('model-speed-test')).toHaveAttribute('hidden');
    fireEvent.click(screen.getByRole('button', { name: 'Speed test' }));
    expect(screen.getByRole('button', { name: 'Run' })).toBeDisabled();
    fireEvent.click(screen.getByRole('combobox', { name: 'Model to test' }));
    fireEvent.click(screen.getByRole('option', { name: /^A\b/ }));
    expect(screen.getByRole('button', { name: 'Run' })).toBeEnabled();
  });

  const mixed = [
    {
      id: 'A',
      status: { value: 'loaded' },
      provider: { id: 'p0', name: 'llamacpp', kind: 'llamacpp' as const },
    },
    {
      id: 'openai/gpt-4o',
      status: { value: 'available' },
      provider: { id: 'p1', name: 'openai', kind: 'openai' as const },
      context_window: 128000,
      capabilities: { vision: true, tools: true, thinking: false },
    },
  ];

  it('a model of another provider has no Load or Unload, reads Available and shows its details', async () => {
    vi.spyOn(modelsApi, 'list').mockResolvedValue(mixed);
    renderWithProviders(<ModelsSection />);
    const row = (await screen.findByText('openai/gpt-4o')).closest(
      '[role="listitem"]',
    ) as HTMLElement;
    expect(within(row).queryByRole('button')).toBeNull();
    expect(within(row).getByText('Available')).toBeTruthy();
    expect(row).toHaveTextContent('128k context · vision · tools');
    expect(screen.getAllByRole('button', { name: /^(Load|Unload)$/ })).toHaveLength(1);
  });

  it('the speed test lists only llama.cpp models', async () => {
    vi.spyOn(modelsApi, 'list').mockResolvedValue(mixed);
    renderWithProviders(<ModelsSection />);
    await screen.findByText('openai/gpt-4o');
    fireEvent.click(screen.getByRole('button', { name: 'Speed test' }));
    fireEvent.click(screen.getByRole('combobox', { name: 'Model to test' }));
    const options = screen.getAllByRole('option').map((o) => o.textContent);
    expect(options.some((t) => t?.startsWith('A'))).toBe(true);
    expect(options.some((t) => t?.includes('openai/gpt-4o'))).toBe(false);
  });

  it('the search also finds a model by its provider name', async () => {
    const many = ['a', 'b', 'c', 'd', 'e'].map((id) => ({
      id,
      status: { value: 'loaded' },
      provider: { id: 'p0', name: 'llamacpp', kind: 'llamacpp' as const },
    }));
    vi.spyOn(modelsApi, 'list').mockResolvedValue([
      ...many,
      {
        id: 'openai/gpt-4o',
        status: { value: 'available' },
        provider: { id: 'p1', name: 'work', kind: 'openai' as const },
      },
    ]);
    renderWithProviders(<ModelsSection />);
    fireEvent.change(await screen.findByLabelText('Search models or providers'), {
      target: { value: 'WORK' },
    });
    expect(screen.getByText('openai/gpt-4o')).toBeTruthy();
    expect(screen.queryByText('a')).toBeNull();
  });

  it("keeps a provider's group where the server lists it (not alphabetical)", async () => {
    const remote = (id: string, name: string) => ({
      id: `${name}/m`,
      status: { value: 'available' },
      provider: { id, name, kind: 'openai' as const },
    });
    vi.spyOn(modelsApi, 'list').mockResolvedValue([
      remote('p2', 'zeta'),
      remote('p3', 'alpha'),
    ] as never);
    renderWithProviders(<ModelsSection />);
    await screen.findByText('zeta/m');
    const headings = screen.getAllByRole('heading', { level: 3 }).map((h) => h.textContent);
    expect(headings.slice(0, 2)).toEqual(['zeta', 'alpha']);
  });

  it('groups by provider under typewriter labels, the server first, and the last row opens Providers', async () => {
    vi.spyOn(modelsApi, 'list').mockResolvedValue([...mixed].reverse() as never);
    renderWithProviders(<ModelsSection />);
    await screen.findByText('openai/gpt-4o');
    const headings = screen.getAllByRole('heading', { level: 3 }).map((h) => h.textContent);
    expect(headings.slice(0, 2)).toEqual(['llamacpp', 'openai']);
    expect(screen.getByText('On this server · one loaded at a time')).toBeTruthy();
    expect(screen.getByRole('button', { name: /Providers/ })).toHaveTextContent(
      'Where the models that are not on this server come from',
    );
  });

  it('a failed list is a red notice with Try again', async () => {
    const list = vi.spyOn(modelsApi, 'list').mockRejectedValue(new Error('down'));
    renderWithProviders(<ModelsSection />);
    expect(await screen.findByRole('alert')).toHaveTextContent('could not be listed');
    list.mockResolvedValue(models);
    fireEvent.click(screen.getByRole('button', { name: 'Try again' }));
    expect(await screen.findByText('Loaded')).toBeTruthy();
  });
});
