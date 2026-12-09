import { afterEach, describe, expect, it, vi } from 'vitest';
import { act, fireEvent, screen, waitFor, within } from '@testing-library/react';
import { ApiError } from '../../../api/client';
import {
  devicesApi,
  devicesKeys,
  type PairedDevice,
  type PairingResult,
} from '../../../api/devices';
import { useToastStore } from '../../../components/ui/toast-store';
import { renderWithProviders } from '../../../test/render';
import { DevicesSection } from './DevicesSection';
import { must } from '../../../test/must';

const live: PairedDevice = {
  id: 'd1',
  name: 'Pixel 9',
  created_at: new Date(2026, 10, 3, 12, 0).getTime(),
  last_seen_at: null,
  revoked_at: null,
  via: 'pairing',
};
const used: PairedDevice = {
  ...live,
  id: 'd2',
  name: 'Old phone',
  last_seen_at: new Date(2026, 10, 4, 12, 0).getTime(),
};
const revoked: PairedDevice = {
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
    expect(screen.queryByText('No devices paired')).toBeNull();
    list.mockResolvedValue([]);
    fireEvent.click(within(alert).getByRole('button', { name: 'Try again' }));
    expect(await screen.findByText('No devices paired')).toBeTruthy();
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

  it('empty: says so and offers Pair a device, which opens the dialog', async () => {
    vi.spyOn(devicesApi, 'list').mockResolvedValue([]);
    renderWithProviders(<DevicesSection />);
    expect(await screen.findByText('No devices paired')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Pair a device' }));
    expect(screen.getByRole('dialog', { name: 'Pair a device' })).toBeTruthy();
  });

  it('a device added by email sign-in says so instead of Paired', async () => {
    vi.spyOn(devicesApi, 'list').mockResolvedValue([{ ...live, via: 'signin' }]);
    renderWithProviders(<DevicesSection />);
    expect(await screen.findByText('Pixel 9')).toBeTruthy();
    const row = must(screen.getAllByRole('listitem')[0], 'first row');
    expect(row.textContent).toContain('Added by sign-in 3 Nov 2026');
    expect(row.textContent).not.toContain('Paired');
  });

  it('rows show name, dates and Never used; a revoked device has a tag and no Revoke button', async () => {
    vi.spyOn(devicesApi, 'list').mockResolvedValue([live, used, revoked]);
    renderWithProviders(<DevicesSection />);
    expect(await screen.findByText('Pixel 9')).toBeTruthy();
    const items = screen.getAllByRole('listitem');
    expect(items[0]?.textContent).toContain('Paired 3 Nov 2026');
    expect(items[0]?.textContent).toContain('Never used');
    expect(items[1]?.textContent).toContain('Last used 4 Nov 2026');
    expect(within(must(items[2], 'third row')).getByText('Revoked')).toBeTruthy();
    expect(within(must(items[2], 'third row')).queryByRole('button')).toBeNull();
    expect(screen.getByRole('button', { name: 'Revoke Pixel 9' })).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'Revoke Lost phone' })).toBeNull();
  });

  it('Revoke asks first; Cancel calls nothing; confirming revokes and refreshes the list', async () => {
    vi.spyOn(devicesApi, 'list').mockResolvedValue([live]);
    const revoke = vi.spyOn(devicesApi, 'revoke').mockResolvedValue({ success: true });
    const { client } = renderWithProviders(<DevicesSection />);
    const spy = vi.spyOn(client, 'invalidateQueries');
    fireEvent.click(await screen.findByRole('button', { name: 'Revoke Pixel 9' }));
    const dialog = screen.getByRole('dialog');
    expect(dialog.textContent).toContain('Pixel 9');
    expect(dialog.textContent).toContain('stops working at once');
    fireEvent.click(within(dialog).getByRole('button', { name: 'Cancel' }));
    expect(revoke).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: 'Revoke Pixel 9' }));
    fireEvent.click(
      within(screen.getByRole('dialog')).getByRole('button', { name: 'Revoke device' }),
    );
    await waitFor(() => expect(revoke).toHaveBeenCalledWith('d1'));
    await waitFor(() => expect(toasts()).toContain('Device revoked'));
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
      fireEvent.click(await screen.findByRole('button', { name: `Revoke ${name}` }));
      fireEvent.click(
        within(screen.getByRole('dialog')).getByRole('button', { name: 'Revoke device' }),
      );
    }
    await waitFor(() => expect(toasts()).toEqual(['Device revoked']));
    finishFirst({ success: true });
    await waitFor(() => expect(toasts()).toEqual(['Device revoked', 'Device revoked']));
  });

  it('a 404 toasts that the device was gone and refreshes the list', async () => {
    vi.spyOn(devicesApi, 'list').mockResolvedValue([live]);
    vi.spyOn(devicesApi, 'revoke').mockRejectedValue(new ApiError(404, {}, 'Device not found'));
    const { client } = renderWithProviders(<DevicesSection />);
    const spy = vi.spyOn(client, 'invalidateQueries');
    fireEvent.click(await screen.findByRole('button', { name: 'Revoke Pixel 9' }));
    fireEvent.click(
      within(screen.getByRole('dialog')).getByRole('button', { name: 'Revoke device' }),
    );
    await waitFor(() => expect(toasts()).toContain('That device was already gone.'));
    expect(spy).toHaveBeenCalledWith({ queryKey: devicesKeys.list });
  });

  it('a failed revoke toasts the message and keeps the row', async () => {
    vi.spyOn(devicesApi, 'list').mockResolvedValue([live]);
    vi.spyOn(devicesApi, 'revoke').mockRejectedValue(new ApiError(500, {}, 'Database is locked'));
    renderWithProviders(<DevicesSection />);
    fireEvent.click(await screen.findByRole('button', { name: 'Revoke Pixel 9' }));
    fireEvent.click(
      within(screen.getByRole('dialog')).getByRole('button', { name: 'Revoke device' }),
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
    fireEvent.click(await screen.findByRole('button', { name: 'Revoke Pixel 9' }));
    fireEvent.click(
      within(screen.getByRole('dialog')).getByRole('button', { name: 'Revoke device' }),
    );
    await waitFor(() => expect(revoke).toHaveBeenCalled());
    await act(async () => {});
    expect(toasts()).toEqual([]);
  });

  it('the pairing dialog keeps its result when the list goes from empty to one row', async () => {
    const result: PairingResult = {
      v: 1,
      base_url: 'https://x.example',
      access: { client_id: 'i.access', client_secret: 's' },
      device: { id: 'd1', token: 'mai_dev_TOKEN' },
      name: 'Pixel 9',
      link: 'myai://pair?p=abc',
    };
    const list = vi.spyOn(devicesApi, 'list').mockResolvedValue([]);
    vi.spyOn(devicesApi, 'create').mockResolvedValue(result);
    renderWithProviders(<DevicesSection />);
    fireEvent.click(await screen.findByRole('button', { name: 'Pair a device' }));
    fireEvent.change(screen.getByRole('textbox', { name: /Device name/ }), {
      target: { value: 'Pixel 9' },
    });
    list.mockResolvedValue([live]);
    fireEvent.click(screen.getByRole('button', { name: 'Create pairing' }));
    expect(await screen.findByRole('img')).toBeTruthy();
    expect(await screen.findByText(/Never used/)).toBeTruthy();
    expect(screen.getByRole('img')).toBeTruthy();
    expect(document.querySelector('pre')?.textContent).toContain('mai_dev_TOKEN');
  });
});
