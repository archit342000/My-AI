import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, screen, waitFor, within } from '@testing-library/react';
import { ApiError } from '../../api/client';
import { providersApi } from '../../api/providers';
import { useToastStore } from '@archit342000/console-react';
import { useSaveLight } from '../../lib/save-light';
import { renderWithProviders } from '../../test/render';
import { makeModel, makeProvider } from '../../test/providers';
import { resetProviderWrites } from './useProviderWrite';
import { ProvidersSection } from './sections/ProvidersSection';

const ok = (over = {}) => ({
  ok: true as const,
  added: [] as string[],
  updated: [],
  unchanged: 0,
  missing: [],
  skipped: 0,
  models: [],
  ...over,
});

const gpt = makeModel();
const mini = makeModel({
  model_id: 'gpt-4o-mini',
  enabled: false,
  context_window: null,
  capabilities: null,
});

function setup(provider = makeProvider({ models: [gpt, mini] })) {
  const list = vi.spyOn(providersApi, 'list').mockResolvedValue([provider]);
  const view = renderWithProviders(<ProvidersSection />, {
    route: `/?settings=providers&provider=${provider.id}`,
  });
  return { list, ...view };
}

/** A notice's whole sentence, which is cut into a bold answer and the rest. */
const whole = (text: string) => (_: string, el: Element | null) =>
  el?.classList.contains('ui-notice__text') === true && el.textContent === text;

describe('ProviderPage', () => {
  beforeEach(() => {
    useToastStore.setState({ toasts: [] });
    useSaveLight.setState({ state: 'idle' } as never);
  });
  afterEach(() => {
    vi.restoreAllMocks();
    resetProviderWrites();
  });

  it('shows the kind, Enabled, Address and a key that is Set, never the key itself', async () => {
    setup();
    expect(await screen.findByText('OpenAI-compatible')).toBeTruthy();
    expect(screen.getByRole('switch', { name: 'Enabled' })).toBeChecked();
    expect(screen.getByText('https://api.openai.com/v1')).toBeTruthy();
    expect(screen.getByText('Set')).toBeTruthy();
    expect(screen.queryByText('None')).toBeNull();
  });

  it('no key reads None in plain words, with no warning anywhere', async () => {
    setup(makeProvider({ has_key: false, models: [] }));
    expect(await screen.findByText('None')).toBeTruthy();
    expect(screen.queryByRole('alert')).toBeNull();
    expect(screen.getByText('No models yet. Refresh the list to fetch them.')).toBeTruthy();
  });

  it("the server's own provider has no Key, shows no address (says who sets it) and no Refresh models", async () => {
    setup(
      makeProvider({ id: 'p0', name: 'llamacpp', kind: 'llamacpp', base_url: '', has_key: false }),
    );
    expect(await screen.findByRole('button', { name: 'Test connection' })).toBeTruthy();
    expect(screen.getByText('Set by the server')).toBeTruthy();
    expect(screen.queryByText('https://api.openai.com/v1')).toBeNull();
    expect(screen.queryByText('Key')).toBeNull();
    expect(screen.queryByRole('button', { name: 'Refresh models' })).toBeNull();
    expect(screen.queryByRole('checkbox', { name: 'Enable new models' })).toBeNull();
    expect(screen.getByRole('button', { name: 'Test connection' })).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Edit provider' })).toBeTruthy();
  });

  it('Enabled applies at once, and the header light reads Saving, then Saved', async () => {
    const { list } = setup();
    let finish: (v: never) => void = () => undefined;
    vi.spyOn(providersApi, 'update').mockReturnValue(new Promise((r) => (finish = r)));
    fireEvent.click(await screen.findByRole('switch', { name: 'Enabled' }));
    await waitFor(() => expect(useSaveLight.getState().state).toBe('saving'));
    finish(makeProvider() as never);
    await waitFor(() => expect(useSaveLight.getState().state).toBe('saved'));
    expect(providersApi.update).toHaveBeenCalledWith('p1', { enabled: false });
    expect(list).toHaveBeenCalledTimes(2);
  });

  it('a passing test is a green notice with the count; a failing one is red with Try again', async () => {
    setup();
    const test = vi
      .spyOn(providersApi, 'test')
      .mockResolvedValueOnce({ ok: true, message: 'openai accepted the request.', model_count: 6 })
      .mockResolvedValueOnce({
        ok: false,
        message: 'The address looks wrong. Check it and try again.',
      })
      .mockResolvedValueOnce({ ok: true, message: 'openai accepted the request.', model_count: 6 });
    fireEvent.click(await screen.findByRole('button', { name: 'Test connection' }));
    expect(
      await screen.findByText(whole('openai accepted the request. 6 models found.')),
    ).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Test connection' }));
    expect(
      await screen.findByText(whole('The address looks wrong. Check it and try again.')),
    ).toBeTruthy();
    expect(screen.queryByText(/Retry/)).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Try again' }));
    await waitFor(() => expect(test).toHaveBeenCalledTimes(3));
    expect(
      await screen.findByText(whole('openai accepted the request. 6 models found.')),
    ).toBeTruthy();
  });

  it('every other control is off while a test runs', async () => {
    setup();
    vi.spyOn(providersApi, 'test').mockReturnValue(new Promise(() => undefined));
    fireEvent.click(await screen.findByRole('button', { name: 'Test connection' }));
    await waitFor(() => expect(screen.getByRole('switch', { name: 'Enabled' })).toBeDisabled());
    expect(screen.getByRole('button', { name: 'Refresh models' })).toBeDisabled();
    expect(screen.getByRole('checkbox', { name: 'Enable new models' })).toBeDisabled();
    expect(screen.getByRole('switch', { name: 'gpt-4o is on' })).toBeDisabled();
  });

  it('a refresh says what changed, and only the models it added carry a New tag', async () => {
    const { list } = setup();
    const refresh = vi
      .spyOn(providersApi, 'refresh')
      .mockResolvedValue(ok({ added: ['gpt-4o-mini'], missing: ['old'] }));
    list.mockResolvedValue([makeProvider({ models: [gpt, mini] })]);
    fireEvent.click(await screen.findByRole('checkbox', { name: 'Enable new models' }));
    fireEvent.click(screen.getByRole('button', { name: 'Refresh models' }));
    expect(
      await screen.findByText(whole('Added 1. 1 is no longer listed by the provider.')),
    ).toBeTruthy();
    expect(refresh).toHaveBeenCalledWith('p1', true);
    // The answer is bold, the rest plain; the count sits in the Models heading.
    expect(screen.getByText('Added 1.').tagName).toBe('STRONG');
    expect(
      screen.getByRole('heading', { level: 3, name: 'Models' }).parentElement,
    ).toHaveTextContent(/\d of 2 on/);
    const tagged = screen.getByText('gpt-4o-mini').closest('.ui-fold') as HTMLElement;
    expect(within(tagged).getByText('New')).toBeTruthy();
    const other = screen.getByText('gpt-4o').closest('.ui-fold') as HTMLElement;
    expect(within(other).queryByText('New')).toBeNull();
  });

  it('a refresh that changed nothing says so; a failed one offers Try again', async () => {
    setup();
    const refresh = vi
      .spyOn(providersApi, 'refresh')
      .mockResolvedValueOnce(ok())
      .mockResolvedValueOnce({
        ok: false,
        message: 'openai is unavailable right now. Try again later.',
      })
      .mockResolvedValueOnce(ok({ added: ['x'] }));
    fireEvent.click(await screen.findByRole('button', { name: 'Refresh models' }));
    expect(await screen.findByText('Nothing changed.')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Refresh models' }));
    expect(await screen.findByText(/unavailable right now/)).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Try again' }));
    expect(await screen.findByText('Added 1.')).toBeTruthy();
    expect(refresh).toHaveBeenCalledTimes(3);
  });

  it('a refresh whose list re-read fails still tags the new models and offers Try again', async () => {
    const { list } = setup();
    vi.spyOn(providersApi, 'refresh').mockResolvedValue(ok({ added: ['gpt-4o-mini'] }));
    fireEvent.click(await screen.findByRole('button', { name: 'Refresh models' }));
    list.mockRejectedValue(new Error('down'));
    expect(await screen.findByText('The list could not be refreshed.')).toBeTruthy();
    expect(await screen.findByText('Added 1.')).toBeTruthy();
    list.mockResolvedValue([makeProvider({ models: [gpt, mini] })]);
    const retries = screen.getAllByRole('button', { name: 'Try again' });
    fireEvent.click(retries[retries.length - 1] as HTMLElement);
    await waitFor(() => expect(screen.queryByText('The list could not be refreshed.')).toBeNull());
    expect(
      within(screen.getByText('gpt-4o-mini').closest('.ui-fold') as HTMLElement).getByText('New'),
    ).toBeTruthy();
  });

  it('a model is a fold-open box: shut it shows its facts and switch; opened it holds the window and three switches', async () => {
    setup();
    const update = vi.spyOn(providersApi, 'updateModel').mockResolvedValue(gpt);
    expect(await screen.findByText('128k context · vision · tools')).toBeTruthy();
    expect(screen.getByText('Nothing known yet')).toBeTruthy();
    expect(screen.queryByLabelText('Context window')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: /^gpt-4o\b(?!-)/ }));
    const box = screen.getByLabelText('Context window');
    expect(box).toHaveValue('128000');
    fireEvent.click(screen.getByRole('switch', { name: 'Thinking' }));
    await waitFor(() =>
      expect(update).toHaveBeenCalledWith('p1', 'gpt-4o', {
        capabilities: { vision: true, tools: true, thinking: true },
      }),
    );
    fireEvent.change(box, { target: { value: '64000' } });
    fireEvent.blur(box);
    await waitFor(() =>
      expect(update).toHaveBeenCalledWith('p1', 'gpt-4o', { context_window: 64000 }),
    );
    fireEvent.click(screen.getByRole('switch', { name: 'gpt-4o is on' }));
    await waitFor(() => expect(update).toHaveBeenCalledWith('p1', 'gpt-4o', { enabled: false }));
  });

  it('a wrong window says so under the box and sends nothing', async () => {
    setup();
    const update = vi.spyOn(providersApi, 'updateModel');
    fireEvent.click(await screen.findByRole('button', { name: /^gpt-4o\b(?!-)/ }));
    const box = screen.getByLabelText('Context window');
    fireEvent.change(box, { target: { value: 'lots' } });
    fireEvent.blur(box);
    expect(
      await screen.findByText('Enter a whole number, or leave it empty if the window is unknown.'),
    ).toBeTruthy();
    expect(update).not.toHaveBeenCalled();
  });

  it("a refused change shows the server's words and puts the old window back", async () => {
    setup();
    vi.spyOn(providersApi, 'updateModel').mockRejectedValue(new ApiError(400, {}, 'Not allowed.'));
    fireEvent.click(await screen.findByRole('button', { name: /^gpt-4o\b(?!-)/ }));
    const box = screen.getByLabelText('Context window');
    fireEvent.change(box, { target: { value: '5' } });
    fireEvent.blur(box);
    expect(await screen.findByText('Not allowed.')).toBeTruthy();
    await waitFor(() => expect(box).toHaveValue('128000'));
  });

  it('a test that cannot be made says so and Try again makes it again', async () => {
    setup();
    const test = vi
      .spyOn(providersApi, 'test')
      .mockRejectedValueOnce(new Error('network down'))
      .mockResolvedValueOnce({ ok: true, message: 'openai accepted the request.', model_count: 1 });
    fireEvent.click(await screen.findByRole('button', { name: 'Test connection' }));
    expect(await screen.findByText('network down')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Try again' }));
    await waitFor(() => expect(test).toHaveBeenCalledTimes(2));
    expect(
      await screen.findByText(whole('openai accepted the request. 1 model found.')),
    ).toBeTruthy();
  });

  it('the New tag goes when the page is left: back to the list and open again shows none', async () => {
    setup();
    vi.spyOn(providersApi, 'refresh').mockResolvedValue(ok({ added: ['gpt-4o-mini'] }));
    fireEvent.click(await screen.findByRole('button', { name: 'Refresh models' }));
    const fold = () => screen.getByText('gpt-4o-mini').closest('.ui-fold') as HTMLElement;
    await waitFor(() => expect(within(fold()).getByText('New')).toBeTruthy());
    fireEvent.click(screen.getByRole('link', { name: 'Providers' }));
    fireEvent.click(await screen.findByRole('button', { name: /openai/ }));
    await screen.findByText('gpt-4o-mini');
    expect(within(fold()).queryByText('New')).toBeNull();
  });

  it('Try again after a refused refresh and a failed re-read releases the provider, then refreshes', async () => {
    const { list } = setup();
    const refresh = vi
      .spyOn(providersApi, 'refresh')
      .mockResolvedValueOnce({
        ok: false,
        message: 'openai is unavailable right now. Try again later.',
      })
      .mockResolvedValueOnce(ok({ added: ['gpt-5'] }));
    list.mockRejectedValue(new Error('down'));
    fireEvent.click(await screen.findByRole('button', { name: 'Refresh models' }));
    await screen.findByText('The list could not be refreshed.');
    list.mockResolvedValue([makeProvider({ models: [gpt, mini] })]);
    // While the provider waits for its list to be read again, Edit provider is off.
    expect(screen.getByRole('button', { name: 'Edit provider' })).toBeDisabled();
    const retries = screen.getAllByRole('button', { name: 'Try again' });
    fireEvent.click(retries[0] as HTMLElement);
    await waitFor(() => expect(refresh).toHaveBeenCalledTimes(2));
    expect(refresh).toHaveBeenLastCalledWith('p1', false);
    expect(await screen.findByText('Added 1.')).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Edit provider' })).toBeEnabled();
  });

  it('Try again does nothing while another change is being saved, so the refusal stays on screen', async () => {
    setup();
    const refresh = vi.spyOn(providersApi, 'refresh').mockResolvedValue({
      ok: false,
      message: 'openai is unavailable right now. Try again later.',
    });
    fireEvent.click(await screen.findByRole('button', { name: 'Refresh models' }));
    await screen.findByText(/unavailable right now/);
    vi.spyOn(providersApi, 'update').mockReturnValue(new Promise(() => undefined));
    fireEvent.click(screen.getByRole('switch', { name: 'Enabled' }));
    await waitFor(() => expect(screen.getByRole('switch', { name: 'Enabled' })).toBeDisabled());
    fireEvent.click(screen.getByRole('button', { name: 'Try again' }));
    expect(refresh).toHaveBeenCalledTimes(1);
    expect(screen.queryByText('Wait for the current change to finish.')).toBeNull();
    expect(screen.getByText(/unavailable right now/)).toBeTruthy();
  });
});
