import { afterEach, describe, expect, it, vi } from 'vitest';
import { act, fireEvent, screen, waitFor, within } from '@testing-library/react';
import { ApiError } from '../../../api/client';
import { devicesApi, devicesKeys, type SignedInDevice } from '../../../api/devices';
import { useToastStore } from '../../../components/ui/toast-store';
import { renderWithProviders } from '../../../test/render';
import { DevicesSection } from './DevicesSection';
import { must } from '../../../test/must';

const live: SignedInDevice = {
  id: 'd1',
  name: 'Pixel 9',
  created_at: new Date(2026, 10, 3, 12, 0).getTime(),
  last_seen_at: null,
  revoked_at: null,
  via: 'pairing',
};
const used: SignedInDevice = {
  ...live,
  id: 'd2',
  name: 'Old phone',
  last_seen_at: new Date(2026, 10, 4, 12, 0).getTime(),
};
const revoked: SignedInDevice = {
  ...live,
  id: 'd3',
  name: 'Lost phone',
  revoked_at: new Date(2026, 10, 5, 12, 0).getTime(),
};
const toasts = () => useToastStore.getState().toasts.map((t) => t.message);

describe('DevicesSection', () => {
  afterEach(() => {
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

  it('empty: says so and offers no action, since sign-in happens on the phone', async () => {
    vi.spyOn(devicesApi, 'list').mockResolvedValue([]);
    renderWithProviders(<DevicesSection />);
    expect(await screen.findByText('No signed-in devices')).toBeTruthy();
    expect(screen.queryByRole('button')).toBeNull();
  });

  it('a device from sign-in and a legacy device from before it show the same text, and no add wording', async () => {
    vi.spyOn(devicesApi, 'list').mockResolvedValue([
      { ...live, via: 'signin' },
      { ...live, id: 'd9', name: 'Legacy', via: 'pairing' },
    ]);
    const { container } = renderWithProviders(<DevicesSection />);
    expect(await screen.findByText('Pixel 9')).toBeTruthy();
    const [signin, legacy] = screen.getAllByRole('listitem');
    expect(must(signin, 'first row').textContent).toContain('Signed in 3 Nov 2026');
    expect(must(legacy, 'second row').textContent).toContain('Signed in 3 Nov 2026');
    expect(container.textContent?.toLowerCase()).not.toMatch(/\bpair/);
  });

  it('rows show name, dates and Never used; a signed-out device has a tag and no Sign out button', async () => {
    vi.spyOn(devicesApi, 'list').mockResolvedValue([live, used, revoked]);
    renderWithProviders(<DevicesSection />);
    expect(await screen.findByText('Pixel 9')).toBeTruthy();
    const items = screen.getAllByRole('listitem');
    expect(items[0]?.textContent).toContain('Signed in 3 Nov 2026');
    expect(items[0]?.textContent).toContain('Never used');
    expect(items[1]?.textContent).toContain('Last used 4 Nov 2026');
    expect(within(must(items[2], 'third row')).getByText('Signed out')).toBeTruthy();
    expect(within(must(items[2], 'third row')).queryByRole('button')).toBeNull();
    expect(screen.getByRole('button', { name: 'Sign out Pixel 9' })).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'Sign out Lost phone' })).toBeNull();
  });

  it('Sign out asks first; Cancel calls nothing; confirming revokes and refreshes the list', async () => {
    vi.spyOn(devicesApi, 'list').mockResolvedValue([live]);
    const revoke = vi.spyOn(devicesApi, 'revoke').mockResolvedValue({ success: true });
    const { client } = renderWithProviders(<DevicesSection />);
    const spy = vi.spyOn(client, 'invalidateQueries');
    fireEvent.click(await screen.findByRole('button', { name: 'Sign out Pixel 9' }));
    const dialog = screen.getByRole('dialog');
    expect(dialog.textContent).toContain('Pixel 9');
    expect(dialog.textContent).toContain('signed out at once');
    fireEvent.click(within(dialog).getByRole('button', { name: 'Cancel' }));
    expect(revoke).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: 'Sign out Pixel 9' }));
    fireEvent.click(
      within(screen.getByRole('dialog')).getByRole('button', { name: 'Sign out' }),
    );
    await waitFor(() => expect(revoke).toHaveBeenCalledWith('d1'));
    await waitFor(() => expect(toasts()).toContain('Device signed out'));
    expect(spy).toHaveBeenCalledWith({ queryKey: devicesKeys.list });
  });

  it('two revokes in a row each get their own toast, even when the first answers last', async () => {
    vi.spyOn(devicesApi, 'list').mockResolvedValue([live, used]);
    let finishFirst: (r: { success: boolean }) => void = () => {};
    vi.spyOn(devicesApi, 'revoke')
      .mockReturnValueOnce(new Promise((resolve) => (finishFirst = resolve)))
      .mockResolvedValueOnce({ success: true });
    renderWithProviders(<DevicesSection />);
    for (const name of ['Pixel 9', 'Old phone']) {
      fireEvent.click(await screen.findByRole('button', { name: `Sign out ${name}` }));
      fireEvent.click(
        within(screen.getByRole('dialog')).getByRole('button', { name: 'Sign out' }),
      );
    }
    await waitFor(() => expect(toasts()).toEqual(['Device signed out']));
    finishFirst({ success: true });
    await waitFor(() => expect(toasts()).toEqual(['Device signed out', 'Device signed out']));
  });

  it('a 404 toasts that the device was gone and refreshes the list', async () => {
    vi.spyOn(devicesApi, 'list').mockResolvedValue([live]);
    vi.spyOn(devicesApi, 'revoke').mockRejectedValue(new ApiError(404, {}, 'Device not found'));
    const { client } = renderWithProviders(<DevicesSection />);
    const spy = vi.spyOn(client, 'invalidateQueries');
    fireEvent.click(await screen.findByRole('button', { name: 'Sign out Pixel 9' }));
    fireEvent.click(
      within(screen.getByRole('dialog')).getByRole('button', { name: 'Sign out' }),
    );
    await waitFor(() => expect(toasts()).toContain('That device was already gone.'));
    expect(spy).toHaveBeenCalledWith({ queryKey: devicesKeys.list });
  });

  it('a failed revoke toasts the message and keeps the row', async () => {
    vi.spyOn(devicesApi, 'list').mockResolvedValue([live]);
    vi.spyOn(devicesApi, 'revoke').mockRejectedValue(new ApiError(500, {}, 'Database is locked'));
    renderWithProviders(<DevicesSection />);
    fireEvent.click(await screen.findByRole('button', { name: 'Sign out Pixel 9' }));
    fireEvent.click(
      within(screen.getByRole('dialog')).getByRole('button', { name: 'Sign out' }),
    );
    await waitFor(() => expect(toasts()).toContain('Database is locked'));
    expect(screen.getByText('Pixel 9')).toBeTruthy();
  });

  it('a 403 adds no toast of its own (the client already showed one)', async () => {
    vi.spyOn(devicesApi, 'list').mockResolvedValue([live]);
    const revoke = vi
      .spyOn(devicesApi, 'revoke')
      .mockRejectedValue(new ApiError(403, {}, 'Forbidden'));
    renderWithProviders(<DevicesSection />);
    fireEvent.click(await screen.findByRole('button', { name: 'Sign out Pixel 9' }));
    fireEvent.click(
      within(screen.getByRole('dialog')).getByRole('button', { name: 'Sign out' }),
    );
    await waitFor(() => expect(revoke).toHaveBeenCalled());
    await act(async () => {});
    expect(toasts()).toEqual([]);
  });
});
