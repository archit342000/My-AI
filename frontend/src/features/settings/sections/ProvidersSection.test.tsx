import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, screen, waitFor } from '@testing-library/react';
import { useLocation } from 'react-router';
import { providersApi } from '../../../api/providers';
import { settingsKeys } from '../../../api/settings';
import { useToastStore } from '@archit342000/console-react';
import { renderWithDataRouter, renderWithProviders } from '../../../test/render';
import { LeaveGuardProvider } from '../LeaveGuardProvider';
import { makeModel, makeProvider } from '../../../test/providers';
import { resetProviderWrites } from '../useProviderWrite';
import { ProvidersSection } from './ProvidersSection';

const KEY = 'sk-distinctive-key-9191';
const response = () => new Response(null) as never;

function Where() {
  return <output data-testid="where">{useLocation().search}</output>;
}
const where = () => screen.getByTestId('where').textContent;
function setup(route = '/?settings=providers') {
  return renderWithProviders(
    <>
      <ProvidersSection />
      <Where />
    </>,
    { route },
  );
}

describe('ProvidersSection', () => {
  beforeEach(() => useToastStore.setState({ toasts: [] }));
  afterEach(() => {
    vi.restoreAllMocks();
    resetProviderWrites();
  });

  it('lists the providers as rows with their kind and models on, and nothing else', async () => {
    vi.spyOn(providersApi, 'list').mockResolvedValue([
      makeProvider({ models: [makeModel(), makeModel({ model_id: 'b', enabled: false })] }),
      makeProvider({ id: 'p2', name: 'claude', kind: 'anthropic', enabled: false, has_key: false }),
    ]);
    setup();
    expect(await screen.findByText('claude')).toBeTruthy();
    expect(screen.getByText(/Where models come from/)).toBeTruthy();
    expect(screen.getByText('Anthropic · no models yet')).toBeTruthy();
    expect(screen.getByText('OpenAI-compatible · 1 of 2 models on')).toBeTruthy();
    expect(screen.getByText('On')).toBeTruthy();
    expect(screen.getByText('Off')).toBeTruthy();
    expect(screen.queryByRole('switch')).toBeNull();
    expect(screen.queryByText(/Key set|No key/)).toBeNull();
  });

  it('says so when there are no providers, and a failed list is a red notice with Try again', async () => {
    const list = vi.spyOn(providersApi, 'list').mockResolvedValue([]);
    const first = setup();
    expect(await screen.findByText('No providers yet.')).toBeTruthy();
    first.unmount();
    list.mockRejectedValue(new Error('down'));
    setup();
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'The providers could not be listed.',
    );
    expect(screen.getByRole('button', { name: 'Try again' })).toBeTruthy();
  });

  it('a row opens that provider in place of the list, and the trail leads back', async () => {
    vi.spyOn(providersApi, 'list').mockResolvedValue([makeProvider()]);
    setup();
    fireEvent.click(await screen.findByRole('button', { name: /openai/ }));
    expect(where()).toBe('?settings=providers&provider=p1');
    expect(await screen.findByRole('button', { name: 'Edit provider' })).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'New provider' })).toBeNull();
    // The help line is the list's own; a provider's page opens without it.
    expect(screen.queryByText(/Where models come from/)).toBeNull();
    fireEvent.click(screen.getByRole('link', { name: 'Providers' }));
    await waitFor(() => expect(where()).toBe('?settings=providers'));
    expect(await screen.findByRole('button', { name: 'New provider' })).toBeTruthy();
  });

  it('an address naming a provider that is not there goes back to the list', async () => {
    vi.spyOn(providersApi, 'list').mockResolvedValue([makeProvider()]);
    setup('/?settings=providers&provider=gone');
    await waitFor(() => expect(where()).toBe('?settings=providers'));
  });

  it('New provider opens the form, a create refreshes the list, and the key is nowhere afterwards', async () => {
    const list = vi.spyOn(providersApi, 'list').mockResolvedValue([]);
    vi.spyOn(providersApi, 'create').mockResolvedValue(makeProvider({ id: 'new' }));
    vi.spyOn(providersApi, 'setKey').mockResolvedValue(response());
    const { container, client } = setup();
    await screen.findByText('No providers yet.');
    fireEvent.click(screen.getByRole('button', { name: 'New provider' }));
    expect(where()).toBe('?settings=providers&form=new');
    fireEvent.change(screen.getByLabelText(/^Name/), { target: { value: 'work' } });
    fireEvent.change(screen.getByLabelText(/^Address/), { target: { value: 'https://x.test/v1' } });
    fireEvent.change(screen.getByLabelText(/^Key/), { target: { value: KEY } });
    list.mockResolvedValue([makeProvider({ id: 'new', name: 'work' })]);
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    expect(await screen.findByText(/^work$/)).toBeTruthy();
    await waitFor(() => expect(screen.queryByRole('form')).toBeNull());
    expect(where()).toBe('?settings=providers');
    expect(container.innerHTML).not.toContain(KEY);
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

  it('the list query does not wait for the network', async () => {
    vi.spyOn(providersApi, 'list').mockResolvedValue([makeProvider()]);
    const { client } = setup();
    await screen.findByText('openai');
    expect(
      client.getQueryCache().find({ queryKey: settingsKeys.providers })?.observers[0]?.options
        .networkMode,
    ).toBe('always');
  });

  it('an edit form that is open keeps its provider when a re-read of the list no longer holds it', async () => {
    const list = vi.spyOn(providersApi, 'list').mockResolvedValue([makeProvider()]);
    const { client } = renderWithDataRouter(
      <LeaveGuardProvider>
        <ProvidersSection />
        <Where />
      </LeaveGuardProvider>,
      { route: '/?settings=providers&provider=p1&form=edit' },
    );
    fireEvent.change(await screen.findByLabelText(/^Name/), { target: { value: 'typed' } });
    list.mockResolvedValue([]);
    await client.invalidateQueries({ queryKey: settingsKeys.providers });
    await waitFor(() => expect(list).toHaveBeenCalledTimes(2));
    expect(screen.getByLabelText(/^Name/)).toHaveValue('typed');
    expect(where()).toBe('?settings=providers&provider=p1&form=edit');
  });

  it('shows no trail until the provider it names is known', async () => {
    vi.spyOn(providersApi, 'list').mockResolvedValue([makeProvider()]);
    setup('/?settings=providers&provider=p1');
    expect(screen.queryByRole('navigation', { name: 'You are here' })).toBeNull();
    expect(await screen.findByRole('navigation', { name: 'You are here' })).toBeTruthy();
  });

  it('an edit form that has not been changed goes back up when its provider is gone', async () => {
    const list = vi.spyOn(providersApi, 'list').mockResolvedValue([makeProvider()]);
    const { client } = setup('/?settings=providers&provider=p1&form=edit');
    await screen.findByLabelText(/^Name/);
    list.mockResolvedValue([]);
    await client.invalidateQueries({ queryKey: settingsKeys.providers });
    await waitFor(() => expect(where()).toBe('?settings=providers'));
  });

  it('names the trail: New provider; a provider; a provider and Edit provider', async () => {
    vi.spyOn(providersApi, 'list').mockResolvedValue([makeProvider()]);
    const first = setup('/?settings=providers&form=new');
    expect(
      await screen.findByText('New provider', { selector: '[aria-current="page"]' }),
    ).toBeTruthy();
    first.unmount();
    const second = setup('/?settings=providers&provider=p1&form=edit');
    expect(
      await screen.findByText('Edit provider', { selector: '[aria-current="page"]' }),
    ).toBeTruthy();
    expect(screen.getByText('openai', { selector: 'nav span' })).toBeTruthy();
    second.unmount();
  });
});
