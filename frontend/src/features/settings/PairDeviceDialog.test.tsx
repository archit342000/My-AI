import { useState } from 'react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { act, fireEvent, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { ApiError } from '../../api/client';
import { devicesApi, devicesKeys, type PairingResult } from '../../api/devices';
import { useToastStore } from '../../components/ui/toast-store';
import { qrPath } from '../../lib/qr';
import { renderWithProviders } from '../../test/render';
import { PairDeviceDialog } from './PairDeviceDialog';
import { must } from '../../test/must';

const LINK = 'myai://pair?p=eyJ2IjoxfQ';
const result: PairingResult = {
  v: 1,
  base_url: 'https://my-ai.example.com',
  access: { client_id: 'abc.access', client_secret: 'cf-secret-VALUE' },
  device: { id: 'dev-1', token: 'mai_dev_TOKEN-VALUE' },
  name: 'Pixel 9',
  link: LINK,
};

function Host({ onClosed = () => {} }: { onClosed?: () => void }) {
  const [open, setOpen] = useState(true);
  return (
    <>
      <button onClick={() => setOpen(true)}>Open pairing</button>
      <PairDeviceDialog
        open={open}
        onClose={() => {
          setOpen(false);
          onClosed();
        }}
      />
    </>
  );
}

async function fillAndCreate(name = 'Pixel 9') {
  fireEvent.change(screen.getByRole('textbox', { name: /Device name/ }), {
    target: { value: name },
  });
  fireEvent.click(screen.getByRole('button', { name: 'Create pairing' }));
}

describe('PairDeviceDialog', () => {
  const clipboard = Object.getOwnPropertyDescriptor(navigator, 'clipboard');
  afterEach(() => {
    vi.restoreAllMocks();
    useToastStore.setState({ toasts: [] });
    // Tests replace the clipboard: put back what the page had.
    if (clipboard) Object.defineProperty(navigator, 'clipboard', clipboard);
    else Reflect.deleteProperty(navigator, 'clipboard');
    window.getSelection()?.removeAllRanges();
  });

  it('limits the name to 80 characters and does not call the API for a blank name', () => {
    const create = vi.spyOn(devicesApi, 'create');
    renderWithProviders(<Host />);
    const input = screen.getByRole('textbox', { name: /Device name/ });
    expect(input.getAttribute('maxlength')).toBe('80');
    const button = screen.getByRole('button', { name: 'Create pairing' });
    expect((button as HTMLButtonElement).disabled).toBe(true);
    fireEvent.change(input, { target: { value: '   ' } });
    fireEvent.submit(must(input.closest('form'), 'form'));
    expect(create).not.toHaveBeenCalled();
  });

  it('shows the QR, the link, the payload and the shown-once notice after creating', async () => {
    const create = vi.spyOn(devicesApi, 'create').mockResolvedValue(result);
    renderWithProviders(<Host />);
    await fillAndCreate('  Pixel 9 ');
    expect(await screen.findByRole('img', { name: /QR code to pair Pixel 9/ })).toBeTruthy();
    expect(create).toHaveBeenCalledWith('Pixel 9');
    expect(screen.getByText(LINK)).toBeTruthy();
    expect(screen.getByText(/shown once/)).toBeTruthy();
    const pre = must(document.querySelector('pre'), 'payload');
    expect(pre.textContent).toContain('mai_dev_TOKEN-VALUE');
    expect(pre.textContent).not.toContain('myai://pair');
    const path = must(screen.getByRole('img').querySelector('path'), 'path');
    expect(path.getAttribute('d')).toBe(qrPath(LINK).d);
    expect(screen.getByRole('button', { name: 'Done' })).toBeTruthy();
    expect(document.activeElement?.textContent).toBe('Scan this with the phone');
  });

  it('shows the server message and keeps the form for a not-configured answer', async () => {
    vi.spyOn(devicesApi, 'create').mockRejectedValue(
      new ApiError(
        503,
        { code: 'pairing_not_configured' },
        'Pairing is not set up on this server.',
      ),
    );
    renderWithProviders(<Host />);
    await fillAndCreate();
    const alert = await screen.findByRole('alert');
    expect(alert.textContent).toContain('Pairing is not set up on this server.');
    expect(screen.queryByRole('img')).toBeNull();
    expect(screen.getByRole('textbox', { name: /Device name/ })).toBeTruthy();
    await waitFor(() => expect(alert.parentElement).toBe(document.activeElement));
  });

  it('a double click calls the API once', async () => {
    let finish: (r: PairingResult) => void = () => {};
    const create = vi
      .spyOn(devicesApi, 'create')
      .mockReturnValue(new Promise<PairingResult>((resolve) => (finish = resolve)));
    renderWithProviders(<Host />);
    fireEvent.change(screen.getByRole('textbox', { name: /Device name/ }), {
      target: { value: 'Pixel' },
    });
    await userEvent.dblClick(screen.getByRole('button', { name: 'Create pairing' }));
    expect(create).toHaveBeenCalledTimes(1);
    await act(async () => finish(result));
  });

  it('refuses to close while the create is pending, and closes once it has finished', async () => {
    let finish: (r: PairingResult) => void = () => {};
    vi.spyOn(devicesApi, 'create').mockReturnValue(
      new Promise<PairingResult>((resolve) => (finish = resolve)),
    );
    const onClosed = vi.fn();
    renderWithProviders(<Host onClosed={onClosed} />);
    await fillAndCreate();
    await screen.findByRole('button', { name: 'Creating…' });
    expect(screen.queryByRole('button', { name: 'Cancel' })).toBeNull();
    fireEvent.keyDown(document, { key: 'Escape' });
    fireEvent.mouseDown(must(document.querySelector('.modal-backdrop'), 'backdrop'));
    fireEvent.click(screen.getByRole('button', { name: 'Close' }));
    expect(onClosed).not.toHaveBeenCalled();
    expect(screen.getByRole('dialog')).toBeTruthy();
    await act(async () => finish(result));
    await screen.findByRole('img');
    fireEvent.keyDown(document, { key: 'Escape' });
    await waitFor(() => expect(onClosed).toHaveBeenCalledTimes(1));
  });

  it('drops the secret when closed: a reopened dialog is empty and the cache holds no copy', async () => {
    vi.spyOn(devicesApi, 'create').mockResolvedValue(result);
    const { client } = renderWithProviders(<Host />);
    await fillAndCreate();
    await screen.findByRole('img');
    fireEvent.click(screen.getByRole('button', { name: 'Done' }));
    expect(screen.queryByRole('dialog')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Open pairing' }));
    expect((screen.getByRole('textbox', { name: /Device name/ }) as HTMLInputElement).value).toBe(
      '',
    );
    expect(screen.queryByRole('img')).toBeNull();
    expect(document.body.textContent).not.toContain('mai_dev_TOKEN-VALUE');
    expect(document.body.textContent).not.toContain('cf-secret-VALUE');
    await waitFor(() => {
      const kept = JSON.stringify(
        client
          .getMutationCache()
          .getAll()
          .map((m) => m.state.data ?? null),
      );
      expect(kept).not.toContain('mai_dev_TOKEN-VALUE');
    });
  });

  it('refreshes the device list when the create resolves, without waiting for the refresh', async () => {
    vi.spyOn(devicesApi, 'create').mockResolvedValue(result);
    const { client } = renderWithProviders(<Host />);
    const spy = vi.spyOn(client, 'invalidateQueries').mockReturnValue(new Promise(() => {}));
    await fillAndCreate();
    expect(await screen.findByRole('img')).toBeTruthy();
    expect(spy).toHaveBeenCalledWith({ queryKey: devicesKeys.list });
  });

  it('copies the link, and falls back to selecting it when the clipboard is missing or refuses', async () => {
    vi.spyOn(devicesApi, 'create').mockResolvedValue(result);
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, 'clipboard', { value: { writeText }, configurable: true });
    renderWithProviders(<Host />);
    await fillAndCreate();
    await screen.findByRole('img');
    fireEvent.click(screen.getByRole('button', { name: 'Copy link' }));
    await waitFor(() => expect(writeText).toHaveBeenCalledWith(LINK));
    await waitFor(() =>
      expect(useToastStore.getState().toasts.map((t) => t.message)).toContain('Link copied'),
    );

    writeText.mockRejectedValue(new Error('denied'));
    fireEvent.click(screen.getByRole('button', { name: 'Copy link' }));
    await waitFor(() =>
      expect(useToastStore.getState().toasts.map((t) => t.message)).toContain(
        'The link is selected. Copy it by hand.',
      ),
    );
    expect(window.getSelection()?.toString()).toBe(LINK);

    useToastStore.setState({ toasts: [] });
    Object.defineProperty(navigator, 'clipboard', { value: undefined, configurable: true });
    fireEvent.click(screen.getByRole('button', { name: 'Copy link' }));
    await waitFor(() => expect(useToastStore.getState().toasts).toHaveLength(1));
  });

  it('never puts a secret in a toast or the console', async () => {
    vi.spyOn(devicesApi, 'create').mockResolvedValue(result);
    const spies = (['log', 'info', 'warn', 'error', 'debug'] as const).map((m) =>
      vi.spyOn(console, m).mockImplementation(() => {}),
    );
    Object.defineProperty(navigator, 'clipboard', { value: undefined, configurable: true });
    renderWithProviders(<Host />);
    await fillAndCreate();
    await screen.findByRole('img');
    fireEvent.click(screen.getByRole('button', { name: 'Copy link' }));
    await waitFor(() => expect(useToastStore.getState().toasts).toHaveLength(1));
    const seen =
      JSON.stringify(spies.flatMap((s) => s.mock.calls)) +
      JSON.stringify(useToastStore.getState().toasts);
    expect(seen).not.toContain('TOKEN-VALUE');
    expect(seen).not.toContain('cf-secret');
  });
});
