import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, fireEvent, screen, waitFor, within } from '@testing-library/react';
import { ApiError } from '../../../api/client';
import { devicesApi, devicesKeys, type SignedInDevice } from '../../../api/devices';
import { useToastStore } from '@archit342000/console-react';
import { renderWithProviders } from '../../../test/render';
import { DevicesSection } from './DevicesSection';
import { must } from '../../../test/must';

// The clock is pinned to Thursday 12 Nov 2026, 15:00, so the short times are stable.
const NOW = new Date(2026, 10, 12, 15, 0);
const live: SignedInDevice = {
  id: 'd1',
  name: 'Pixel 9',
  created_at: new Date(2026, 10, 9, 12, 0).getTime(), // Mon
  last_seen_at: null,
  revoked_at: null,
  via: 'pairing',
};
const used: SignedInDevice = {
  ...live,
  id: 'd2',
  name: 'Old phone',
  created_at: new Date(2026, 9, 3, 12, 0).getTime(), // 3 Oct
  last_seen_at: new Date(2026, 10, 12, 13, 58).getTime(), // today
};
const revoked: SignedInDevice = {
  ...live,
  id: 'd3',
  name: 'Lost phone',
  created_at: new Date(2025, 11, 2, 12, 0).getTime(), // 2 Dec 2025
  last_seen_at: new Date(2026, 10, 5, 12, 0).getTime(), // 5 Nov
  revoked_at: new Date(2026, 10, 6, 12, 0).getTime(),
};
const toasts = () => useToastStore.getState().toasts.map((t) => t.message);
const signOutButton = (name: string) => screen.getByRole('button', { name: `Sign out ${name}` });

async function ask(name = 'Pixel 9') {
  fireEvent.click(await screen.findByRole('button', { name: `Sign out ${name}` }));
  return screen.getByRole('group', { name: new RegExp(`Sign out ${name}\\?`) });
}

describe('DevicesSection', () => {
  beforeEach(() => {
    vi.useFakeTimers({ toFake: ['Date'], now: NOW });
  });
  afterEach(() => {
    vi.useRealTimers();
    vi.restoreAllMocks();
    useToastStore.setState({ toasts: [] });
  });

  it('shows a placeholder while loading', () => {
    vi.spyOn(devicesApi, 'list').mockReturnValue(new Promise(() => {}));
    renderWithProviders(<DevicesSection />);
    expect(screen.getByRole('status', { name: 'Loading' })).toBeTruthy();
  });

  it('a failed list shows a notice with Try again, not the empty state', async () => {
    const list = vi.spyOn(devicesApi, 'list').mockRejectedValueOnce(new Error('boom'));
    renderWithProviders(<DevicesSection />);
    const alert = await screen.findByRole('alert');
    expect(alert.textContent).toContain('could not be loaded');
    expect(screen.queryByText('No signed-in devices')).toBeNull();
    list.mockResolvedValue([]);
    fireEvent.click(within(alert).getByRole('button', { name: 'Try again' }));
    expect(await screen.findByText('No signed-in devices')).toBeTruthy();
  });

  it('a failed refresh keeps the devices already shown', async () => {
    const list = vi.spyOn(devicesApi, 'list').mockResolvedValue([live]);
    const { client } = renderWithProviders(<DevicesSection />);
    await screen.findByText('Pixel 9');
    list.mockRejectedValue(new Error('boom'));
    await act(async () => {
      await client.invalidateQueries({ queryKey: devicesKeys.list });
    });
    await waitFor(() => expect(list).toHaveBeenCalledTimes(2));
    expect(screen.getByText('Pixel 9')).toBeTruthy();
    expect(screen.queryByRole('alert')).toBeNull();
  });

  it('empty: says how a phone gets here, offers no action and no last line', async () => {
    vi.spyOn(devicesApi, 'list').mockResolvedValue([]);
    const { container } = renderWithProviders(<DevicesSection />);
    expect(await screen.findByText('No signed-in devices')).toBeTruthy();
    expect(container.textContent).toContain(
      'Sign in with your email in the My AI app on your phone',
    );
    expect(screen.queryByRole('button')).toBeNull();
    expect(container.textContent).not.toContain('To add a phone');
    // The drawing has the empty state alone, with no lead sentence above it.
    expect(container.textContent).not.toContain('Phones signed in with your account');
  });

  it('rows show the icon, name and short times; the last line says how a phone is added; no add wording', async () => {
    vi.spyOn(devicesApi, 'list').mockResolvedValue([live, used, revoked]);
    const { container } = renderWithProviders(<DevicesSection />);
    expect(await screen.findByText('Pixel 9')).toBeTruthy();
    const items = screen.getAllByRole('listitem');
    expect(items).toHaveLength(3);
    expect(must(items[0], 'first row').textContent).toContain('Signed in Mon · Never used');
    expect(must(items[1], 'second row').textContent).toContain('Signed in 3 Oct · Last used 13:58');
    expect(must(items[2], 'third row').textContent).toContain(
      'Signed in 2 Dec 2025 · Last used 5 Nov',
    );
    for (const row of items) expect(row.querySelector('svg')).toBeTruthy();
    expect(container.textContent).toContain(
      'To add a phone, sign in with your email in the My AI app on it.',
    );
    expect(container.textContent?.toLowerCase()).not.toMatch(/\bpair/);
  });

  it('a signed-out device keeps its row, muted, with a tag and no Sign out button', async () => {
    vi.spyOn(devicesApi, 'list').mockResolvedValue([live, revoked]);
    renderWithProviders(<DevicesSection />);
    await screen.findByText('Pixel 9');
    const row = must(screen.getAllByRole('listitem')[1], 'signed-out row');
    expect(within(row).getByText('Signed out')).toBeTruthy();
    expect(within(row).queryByRole('button')).toBeNull();
    expect(row.className).toContain('dev-row--out');
    expect(screen.queryByRole('button', { name: 'Sign out Lost phone' })).toBeNull();
  });

  it('Sign out turns the row into the question, with no pop-up; Keep puts the row back and calls nothing', async () => {
    vi.spyOn(devicesApi, 'list').mockResolvedValue([live]);
    const revoke = vi.spyOn(devicesApi, 'revoke').mockResolvedValue({ success: true });
    renderWithProviders(<DevicesSection />);
    const question = await ask();
    expect(screen.queryByRole('dialog')).toBeNull();
    expect(question.textContent).toContain('Sign out Pixel 9? It stops syncing at once.');
    const keep = within(question).getByRole('button', { name: 'Keep' });
    expect(document.activeElement).toBe(keep);
    expect(within(question).getByRole('button', { name: 'Sign out' })).toBeTruthy();
    fireEvent.click(keep);
    expect(revoke).not.toHaveBeenCalled();
    expect(screen.queryByRole('group')).toBeNull();
    expect(document.activeElement).toBe(signOutButton('Pixel 9'));
  });

  it('Escape keeps', async () => {
    vi.spyOn(devicesApi, 'list').mockResolvedValue([live]);
    const revoke = vi.spyOn(devicesApi, 'revoke').mockResolvedValue({ success: true });
    renderWithProviders(<DevicesSection />);
    const question = await ask();
    fireEvent.keyDown(question, { key: 'Escape' });
    expect(screen.queryByRole('group')).toBeNull();
    expect(revoke).not.toHaveBeenCalled();
    expect(document.activeElement).toBe(signOutButton('Pixel 9'));
  });

  it('only one row asks at a time: pressing another row moves the question and focuses its Keep', async () => {
    vi.spyOn(devicesApi, 'list').mockResolvedValue([live, used]);
    renderWithProviders(<DevicesSection />);
    await ask('Pixel 9');
    // The other row's button is not dimmed while a question is open.
    const other = signOutButton('Old phone') as HTMLButtonElement;
    expect(other.disabled).toBe(false);
    fireEvent.click(other);
    expect(screen.getAllByRole('group')).toHaveLength(1);
    const moved = screen.getByRole('group', { name: /Sign out Old phone\?/ });
    expect(screen.getByRole('button', { name: 'Sign out Pixel 9' })).toBeTruthy();
    expect(document.activeElement).toBe(within(moved).getByRole('button', { name: 'Keep' }));
  });

  it('while a sign-out runs the other rows cannot take the question away', async () => {
    vi.spyOn(devicesApi, 'list').mockResolvedValue([live, used]);
    let finish: (r: { success: boolean }) => void = () => {};
    vi.spyOn(devicesApi, 'revoke').mockReturnValue(new Promise((resolve) => (finish = resolve)));
    renderWithProviders(<DevicesSection />);
    const question = await ask('Pixel 9');
    fireEvent.click(within(question).getByRole('button', { name: 'Sign out' }));
    await waitFor(() =>
      expect((signOutButton('Old phone') as HTMLButtonElement).disabled).toBe(true),
    );
    fireEvent.click(signOutButton('Old phone'));
    expect(screen.getByRole('group', { name: /Sign out Pixel 9\?/ })).toBeTruthy();
    await act(async () => finish({ success: true }));
    await waitFor(() => expect(screen.queryByRole('group')).toBeNull());
  });

  it('an asked device that is no longer in the list leaves nothing off', async () => {
    const list = vi.spyOn(devicesApi, 'list').mockResolvedValue([live, used]);
    const { client } = renderWithProviders(<DevicesSection />);
    await ask('Pixel 9');
    list.mockResolvedValue([used]);
    await act(async () => {
      await client.invalidateQueries({ queryKey: devicesKeys.list });
    });
    await waitFor(() => expect(screen.queryByText('Pixel 9')).toBeNull());
    expect((signOutButton('Old phone') as HTMLButtonElement).disabled).toBe(false);
  });

  it('an asked device that was signed out elsewhere closes the question', async () => {
    const list = vi.spyOn(devicesApi, 'list').mockResolvedValue([live]);
    const { client } = renderWithProviders(<DevicesSection />);
    await ask();
    list.mockResolvedValue([{ ...live, revoked_at: NOW.getTime() }]);
    await act(async () => {
      await client.invalidateQueries({ queryKey: devicesKeys.list });
    });
    await waitFor(() => expect(screen.queryByRole('group')).toBeNull());
    expect(screen.getByText('Signed out')).toBeTruthy();
  });

  it('confirming revokes, refreshes the list and says so; both buttons are off while it runs', async () => {
    vi.spyOn(devicesApi, 'list').mockResolvedValue([live]);
    let finish: (r: { success: boolean }) => void = () => {};
    const revoke = vi
      .spyOn(devicesApi, 'revoke')
      .mockReturnValue(new Promise((resolve) => (finish = resolve)));
    const { client } = renderWithProviders(<DevicesSection />);
    const spy = vi.spyOn(client, 'invalidateQueries');
    const question = await ask();
    fireEvent.click(within(question).getByRole('button', { name: 'Sign out' }));
    await waitFor(() => expect(revoke).toHaveBeenCalledWith('d1'));
    await waitFor(() =>
      expect(
        (within(question).getByRole('button', { name: 'Keep' }) as HTMLButtonElement).disabled,
      ).toBe(true),
    );
    expect(
      (within(question).getByRole('button', { name: 'Sign out' }) as HTMLButtonElement).disabled,
    ).toBe(true);
    await act(async () => finish({ success: true }));
    await waitFor(() => expect(toasts()).toEqual(['Device signed out']));
    expect(spy).toHaveBeenCalledWith({ queryKey: devicesKeys.list });
    expect(screen.queryByRole('group')).toBeNull();
  });

  it('a 404 toasts that the device was gone and refreshes the list', async () => {
    vi.spyOn(devicesApi, 'list').mockResolvedValue([live]);
    vi.spyOn(devicesApi, 'revoke').mockRejectedValue(new ApiError(404, {}, 'Device not found'));
    const { client } = renderWithProviders(<DevicesSection />);
    const spy = vi.spyOn(client, 'invalidateQueries');
    const question = await ask();
    fireEvent.click(within(question).getByRole('button', { name: 'Sign out' }));
    await waitFor(() => expect(toasts()).toEqual(['That device was already gone.']));
    expect(spy).toHaveBeenCalledWith({ queryKey: devicesKeys.list });
  });

  it('a failed revoke toasts what to do, closes the question and keeps the row', async () => {
    vi.spyOn(devicesApi, 'list').mockResolvedValue([live]);
    vi.spyOn(devicesApi, 'revoke').mockRejectedValue(new ApiError(500, {}, 'Database is locked'));
    renderWithProviders(<DevicesSection />);
    const question = await ask();
    fireEvent.click(within(question).getByRole('button', { name: 'Sign out' }));
    await waitFor(() => expect(toasts()).toEqual(["Couldn't sign the device out. Try again."]));
    expect(screen.queryByRole('group')).toBeNull();
    expect(document.activeElement).toBe(signOutButton('Pixel 9'));
  });

  it.each([401, 403])('a %i adds no toast of its own', async (status) => {
    vi.spyOn(devicesApi, 'list').mockResolvedValue([live]);
    const revoke = vi.spyOn(devicesApi, 'revoke').mockRejectedValue(new ApiError(status, {}, 'No'));
    renderWithProviders(<DevicesSection />);
    const question = await ask();
    fireEvent.click(within(question).getByRole('button', { name: 'Sign out' }));
    await waitFor(() => expect(revoke).toHaveBeenCalled());
    await act(async () => {});
    expect(toasts()).toEqual([]);
  });
});
