import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, screen, waitFor, within } from '@testing-library/react';
import { chatsApi } from '../../../api/chats';
import { modelsApi, personasApi } from '../../../api/settings';
import { resetSaveLight, useSaveLight } from '../../../lib/save-light';
import { initUserStorage } from '../../../lib/user-storage';
import { useSettingsStore } from '../../../state/settings-store';
import { useUserStore } from '../../../state/user-store';
import { renderWithProviders } from '../../../test/render';
import { ChatSection } from './ChatSection';

const ADMIN = { id: 'a1', email: 'a@x', role: 'admin' } as const;
const store = () => useSettingsStore.getState();

function typeAnswer(name: string, value: string) {
  const box = screen.getByRole('spinbutton', { name });
  fireEvent.change(box, { target: { value } });
  fireEvent.blur(box);
}

describe('ChatSection', () => {
  beforeEach(() => {
    localStorage.clear();
    initUserStorage(ADMIN);
    useUserStore.setState({ user: ADMIN });
    store().hydrate();
    store().resetToDefaults();
    resetSaveLight();
    vi.spyOn(modelsApi, 'list').mockResolvedValue([
      { id: 'm1', name: 'Model 1' },
      { id: 'm2', name: 'Model 2' },
    ] as never);
    vi.spyOn(personasApi, 'list').mockResolvedValue([
      { id: 'p1', name: 'Careful reviewer' },
    ] as never);
  });
  afterEach(() => {
    vi.restoreAllMocks();
    store().resetToDefaults();
  });

  it('choosing a model keeps it at once and lights Saved', async () => {
    renderWithProviders(<ChatSection />);
    expect(useSaveLight.getState().state).toBe('idle');
    fireEvent.click(screen.getByRole('combobox', { name: 'Model' }));
    fireEvent.click(await screen.findByRole('option', { name: /m2/ }));
    expect(store().model).toBe('m2');
    expect(useSaveLight.getState().state).toBe('saved');
  });

  it('groups the picker by provider with window and capabilities, and keeps the routing id', async () => {
    vi.spyOn(modelsApi, 'list').mockResolvedValue([
      {
        id: 'm1',
        status: { value: 'loaded' },
        provider: { id: 'p0', name: 'llamacpp', kind: 'llamacpp' },
      },
      {
        id: 'openai/gpt-4o',
        status: { value: 'available' },
        provider: { id: 'p1', name: 'openai', kind: 'openai' },
        context_window: 128000,
        capabilities: { vision: true, tools: true, thinking: false },
      },
    ] as never);
    renderWithProviders(<ChatSection />);
    fireEvent.click(screen.getByRole('combobox', { name: 'Model' }));
    const listbox = await screen.findByRole('listbox');
    await within(listbox).findByText('128k context · vision · tools');
    const headings = within(listbox)
      .getAllByRole('group')
      .map((g) => g.getAttribute('aria-label'));
    expect(headings).toEqual(['llamacpp', 'openai']);
    fireEvent.click(within(listbox).getByRole('option', { name: /openai\/gpt-4o/ }));
    expect(store().model).toBe('openai/gpt-4o');
  });

  it("a model on this server ends in a status word, a provider's model has none", async () => {
    vi.spyOn(modelsApi, 'list').mockResolvedValue([
      {
        id: 'm1',
        status: { value: 'loaded' },
        provider: { id: 'p0', name: 'llamacpp', kind: 'llamacpp' },
      },
      {
        id: 'm0',
        status: { value: 'unloaded' },
        provider: { id: 'p0', name: 'llamacpp', kind: 'llamacpp' },
      },
      {
        id: 'openai/gpt-4o',
        status: { value: 'available' },
        provider: { id: 'p1', name: 'openai', kind: 'openai' },
      },
    ] as never);
    renderWithProviders(<ChatSection />);
    fireEvent.click(screen.getByRole('combobox', { name: 'Model' }));
    const listbox = await screen.findByRole('listbox');
    await within(listbox).findByRole('option', { name: /^m1/ });
    const option = (name: RegExp) => within(listbox).getByRole('option', { name });
    expect(within(option(/^m1/)).getByText('Loaded')).toBeTruthy();
    expect(within(option(/^m0/)).getByText('Not loaded')).toBeTruthy();
    expect(within(option(/openai\/gpt-4o/)).queryByText(/Loaded|Loading|Not loaded/)).toBeNull();
  });

  it('the picker has no search box, its pop-up carries the box name the list styles key on, and a model that cannot chat reads so', async () => {
    vi.spyOn(modelsApi, 'list').mockResolvedValue([
      {
        id: 'm1',
        status: { value: 'loaded' },
        provider: { id: 'p0', name: 'llamacpp', kind: 'llamacpp' },
      },
      {
        id: 'nomic-embed-text',
        status: { value: 'loaded' },
        provider: { id: 'p0', name: 'llamacpp', kind: 'llamacpp' },
        capabilities: { embedding: true },
      },
    ] as never);
    renderWithProviders(<ChatSection />);
    fireEvent.click(screen.getByRole('combobox', { name: 'Model' }));
    const listbox = await screen.findByRole('listbox');
    // `settings.css` styles the Model list through this label (width, rows, the sheet's title).
    expect(listbox.getAttribute('aria-label')).toBe('Model');
    expect(within(listbox).queryByRole('searchbox')).toBeNull();
    const other = await within(listbox).findByRole('option', { name: /nomic-embed-text/ });
    expect(within(other).getByText('Cannot answer chat')).toBeTruthy();
    expect(within(other).queryByText(/Loaded|Loading|Not loaded/)).toBeNull();
  });

  it('the thinking profile is a choice of three; None turns thinking off', () => {
    renderWithProviders(<ChatSection />);
    const group = screen.getByRole('radiogroup', { name: 'Thinking profile' });
    fireEvent.click(within(group).getByRole('radio', { name: 'None' }));
    expect(store().sampling.thinking_profile).toBe('none');
    expect(store().sampling.enable_thinking).toBe(false);
  });

  it('a persona can be chosen and taken off again', async () => {
    renderWithProviders(<ChatSection />);
    await waitFor(() => expect(personasApi.list).toHaveBeenCalled());
    fireEvent.click(screen.getByRole('combobox', { name: 'Persona' }));
    fireEvent.click(await screen.findByRole('option', { name: 'Careful reviewer' }));
    expect(store().personaId).toBe('p1');
    fireEvent.click(screen.getByRole('combobox', { name: 'Persona' }));
    fireEvent.click(screen.getByRole('option', { name: 'None' }));
    expect(store().personaId).toBeNull();
  });

  it('memory use, the longest answer and the thinking budget go to the store', () => {
    renderWithProviders(<ChatSection />);
    fireEvent.click(screen.getByRole('switch', { name: /Use what it remembers about you/ }));
    expect(store().userPreferences).toBe(false);
    typeAnswer('Longest answer', '2048');
    expect(store().sampling.max_tokens).toBe(2048);
    fireEvent.change(screen.getByRole('slider', { name: 'Thinking budget' }), {
      target: { value: '500' },
    });
    expect(store().sampling.thinking_budget_tokens).toBe(500);
  });

  it('temperature and top P are sliders that stay with the model until one is moved, and can go back', () => {
    renderWithProviders(<ChatSection />);
    expect(store().sampling.temperature).toBeUndefined();
    expect(screen.getAllByText(/Using the model's own setting/)).toHaveLength(2);
    expect(screen.queryByRole('button', { name: "Use the model's own" })).toBeNull();
    const temperature = screen.getByRole('slider', { name: 'Temperature' });
    fireEvent.change(temperature, { target: { value: '0.4' } });
    expect(store().sampling.temperature).toBe(0.4);
    expect(screen.getAllByText(/Using the model's own setting/)).toHaveLength(1);
    fireEvent.click(screen.getByRole('button', { name: "Use the model's own" }));
    expect(store().sampling.temperature).toBeUndefined();
    const topP = screen.getByRole('slider', { name: 'Top P' });
    expect(topP).toHaveAttribute('min', '0');
    expect(topP).toHaveAttribute('max', '1');
    expect(temperature).toHaveAttribute('min', '0');
    expect(temperature).toHaveAttribute('max', '2');
    fireEvent.change(topP, { target: { value: '0.9' } });
    expect(store().sampling.top_p).toBe(0.9);
    // Top P goes back to the model's own the same way.
    fireEvent.click(screen.getByRole('button', { name: "Use the model's own" }));
    expect(store().sampling.top_p).toBeUndefined();
    expect(screen.getAllByText(/Using the model's own setting/)).toHaveLength(2);
  });

  it('the longest answer is a number box kept inside its range, and a blank box goes back', () => {
    renderWithProviders(<ChatSection />);
    typeAnswer('Longest answer', '999999');
    expect(store().defaults.sampling.max_tokens).toBe(32768);
    typeAnswer('Longest answer', '10');
    expect(store().defaults.sampling.max_tokens).toBe(256);
    typeAnswer('Longest answer', '');
    expect(store().defaults.sampling.max_tokens).toBe(256);
    expect(
      (screen.getByRole('spinbutton', { name: 'Longest answer' }) as HTMLInputElement).value,
    ).toBe('256');
  });

  it('away from a chat there is one set of values: what every new chat starts with', () => {
    renderWithProviders(<ChatSection />);
    expect(screen.getByText(/what every new chat starts with/)).toBeTruthy();
    expect(screen.queryByText('New chats start with')).toBeNull();
    typeAnswer('Longest answer', '1024');
    expect(store().defaults.sampling.max_tokens).toBe(1024);
  });

  it('over a chat it says whose values these are, and lists what new chats start with apart', async () => {
    vi.spyOn(chatsApi, 'get').mockResolvedValue({
      id: 'c1',
      title: 'Flaky login test',
      messages: [],
    } as never);
    store().enterChat();
    renderWithProviders(<ChatSection />, { route: '/chat/c1', path: '/chat/:chatId' });
    expect(await screen.findByText(/These apply to "Flaky login test"/)).toBeTruthy();
    expect(screen.getByText('New chats start with')).toBeTruthy();

    // The chat's own value changes; the starting value of new chats does not.
    const before = store().defaults.sampling.max_tokens;
    typeAnswer('Longest answer', '512');
    expect(store().sampling.max_tokens).toBe(512);
    expect(store().defaults.sampling.max_tokens).toBe(before);

    // And the other way round.
    typeAnswer('Longest answer in new chats', '2048');
    fireEvent.change(screen.getByRole('slider', { name: 'Thinking budget in new chats' }), {
      target: { value: '300' },
    });
    fireEvent.click(
      within(screen.getByRole('radiogroup', { name: 'Thinking profile for new chats' })).getByRole(
        'radio',
        {
          name: 'Precision',
        },
      ),
    );
    const memory = screen.getAllByRole('switch', { name: /Use what it remembers about you/ })[1];
    if (!memory) throw new Error('the memory switch is missing');
    fireEvent.click(memory);
    expect(store().defaults.sampling.max_tokens).toBe(2048);
    expect(store().defaults.sampling.thinking_budget_tokens).toBe(300);
    expect(store().defaults.sampling.thinking_profile).toBe('precision');
    expect(store().defaults.userPreferences).toBe(false);
    expect(store().sampling.max_tokens).toBe(512);
  });
});
