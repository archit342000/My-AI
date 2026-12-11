import { ApiError } from '../../api/client';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, screen, waitFor, within } from '@testing-library/react';
import { renderWithProviders } from '../../test/render';
import { ADMIN, USER, signInAs } from '../../test/roles';
import { LogsPage } from './LogsPage';
import { logsApi } from './logsApi';

// jsdom has no CSS, so the table and the phone's ruled rows are both in the page: look in the table.
const inTable = () => within(screen.getByTestId('logs-table'));

describe('LogsPage by role', () => {
  afterEach(() => vi.restoreAllMocks());

  it('a user sees "Not available" and no logs request is made', async () => {
    signInAs(USER);
    const stream = vi.spyOn(logsApi, 'stream').mockResolvedValue([]);
    const tables = vi
      .spyOn(logsApi, 'dbTables')
      .mockResolvedValue({ chat_tables: [], global_tables: [] });
    renderWithProviders(<LogsPage />);
    expect(screen.getByText('Not available')).toBeInTheDocument();
    expect(
      screen.getByText('The logs are only available to the administrator.'),
    ).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Go home' })).toBeInTheDocument();
    await new Promise((r) => setTimeout(r, 20));
    expect(stream).not.toHaveBeenCalled();
    expect(tables).not.toHaveBeenCalled();
  });

  it('the admin gets the viewer and its request', async () => {
    signInAs(ADMIN);
    const stream = vi.spyOn(logsApi, 'stream').mockResolvedValue([]);
    renderWithProviders(<LogsPage />);
    expect(screen.queryByText('Not available')).toBeNull();
    await vi.waitFor(() => expect(stream).toHaveBeenCalled());
  });
});

describe('LogsPage Refresh', () => {
  afterEach(() => vi.restoreAllMocks());

  it('is a page action in the header, not a control of the filter row, and loads again when pressed', async () => {
    signInAs(ADMIN);
    const stream = vi.spyOn(logsApi, 'stream').mockResolvedValue([]);
    renderWithProviders(<LogsPage />);
    const refresh = await screen.findByRole('button', { name: 'Refresh' });
    expect(refresh.closest('.logs-tools')).toBeNull();
    await vi.waitFor(() => expect(stream).toHaveBeenCalledTimes(1));
    fireEvent.click(refresh);
    await vi.waitFor(() => expect(stream).toHaveBeenCalledTimes(2));
  });
});

describe('LogsPage expanded rows', () => {
  afterEach(() => vi.restoreAllMocks());

  it('keeps the same row open when a refresh puts a new row in front of it', async () => {
    signInAs(ADMIN);
    const older = { timestamp: '2026-11-10T10:00:00', url: '/api/older', status: 200 };
    const newer = { timestamp: '2026-11-10T10:00:05', url: '/api/newer', status: 201 };
    const stream = vi.spyOn(logsApi, 'stream').mockResolvedValue([older]);
    const { client } = renderWithProviders(<LogsPage />);
    await screen.findByTestId('logs-table');
    const row = await inTable().findByRole('button', { name: /\/api\/older/ });
    expect(row.getAttribute('aria-expanded')).toBe('false');
    fireEvent.click(row);
    expect(row.getAttribute('aria-expanded')).toBe('true');
    expect(document.querySelector('.logs-json')?.textContent).toContain('/api/older');
    stream.mockResolvedValue([newer, older]);
    await client.invalidateQueries({ queryKey: ['logs'] });
    await waitFor(() =>
      expect(inTable().getByRole('button', { name: /\/api\/newer/ })).toBeInTheDocument(),
    );
    // exactly one detail row, and it still belongs to the older entry
    const details = screen.getByTestId('logs-table').querySelectorAll('.logs-json');
    expect(details).toHaveLength(1);
    expect(details[0]?.textContent).toContain('/api/older');
    expect(details[0]?.textContent).not.toContain('/api/newer');
    // the same entry is the one that shows as open in the phone's list too
    const phoneBodies = screen
      .getByRole('list', { name: 'Entries' })
      .querySelectorAll('.logs-json');
    expect(phoneBodies).toHaveLength(1);
    expect(phoneBodies[0]?.textContent).toContain('/api/older');
  });

  it('a row is one line with its time, name and the rest; opening it shows the whole entry and a way to the chat', async () => {
    signInAs(ADMIN);
    vi.spyOn(logsApi, 'stream').mockResolvedValue([
      {
        timestamp: '2026-11-10T14:01:31',
        method: 'POST',
        url: '/v1/chat',
        status: 200,
        chat_id: 'c9',
        body: { a: 1 },
      },
    ]);
    renderWithProviders(<LogsPage />);
    await screen.findByTestId('logs-table');
    const table = inTable();
    const row = await table.findByRole('button', { name: /POST/ });
    const line = row.closest('tr') as HTMLElement;
    expect(line).toHaveTextContent('14:01:31');
    expect(line).toHaveTextContent('POST');
    // The method is the source; the chat is a link in the row, so neither repeats in the line.
    expect(line).toHaveTextContent('/v1/chat · 200');
    expect(line).not.toHaveTextContent('c9');
    expect(line).toHaveTextContent('OK');
    expect(table.getByRole('link', { name: 'Open the chat' }).getAttribute('href')).toBe(
      '/chat/c9',
    );
    expect(document.querySelector('.logs-json')).toBeNull();
    fireEvent.click(row);
    expect(document.querySelector('.logs-json')?.textContent).toContain('"a": 1');
    fireEvent.click(row);
    expect(document.querySelector('.logs-json')).toBeNull();
  });
});

describe('LogsPage filter and states', () => {
  afterEach(() => vi.restoreAllMocks());
  const lines = ['INFO server started', 'ERROR could not reach the model', 'WARNING slow answer'];

  it('narrows the entries by the words typed', async () => {
    signInAs(ADMIN);
    vi.spyOn(logsApi, 'stream').mockResolvedValue(lines);
    renderWithProviders(<LogsPage />);
    fireEvent.click(await screen.findByRole('radio', { name: 'App' }));
    await screen.findByTestId('logs-table');
    expect(inTable().getByRole('button', { name: /server started/ })).toBeTruthy();
    fireEvent.change(screen.getByLabelText('Filter entries'), {
      target: { value: 'MODEL' },
    });
    expect(inTable().queryByRole('button', { name: /server started/ })).toBeNull();
    expect(inTable().getByRole('button', { name: /could not reach the model/ })).toBeTruthy();
    fireEvent.change(screen.getByLabelText('Filter entries'), {
      target: { value: 'zzz' },
    });
    expect(screen.getByText('Nothing matches')).toBeTruthy();
  });

  it('the app log can be narrowed to chosen levels', async () => {
    signInAs(ADMIN);
    vi.spyOn(logsApi, 'stream').mockResolvedValue(lines);
    renderWithProviders(<LogsPage />);
    fireEvent.click(await screen.findByRole('radio', { name: 'App' }));
    await screen.findByTestId('logs-table');
    // Info, Warning and Error are on and Debug is off, as drawn.
    const error = screen.getByRole('button', { name: 'Error' });
    expect(error.getAttribute('aria-pressed')).toBe('true');
    expect(screen.getByRole('button', { name: 'Debug' }).getAttribute('aria-pressed')).toBe(
      'false',
    );
    fireEvent.click(error);
    expect(error.getAttribute('aria-pressed')).toBe('false');
    expect(inTable().queryByRole('button', { name: /could not reach the model/ })).toBeNull();
    expect(inTable().getByRole('button', { name: /slow answer/ })).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Warning' }));
    expect(inTable().queryByRole('button', { name: /slow answer/ })).toBeNull();
    expect(inTable().getByRole('button', { name: /server started/ })).toBeTruthy();
  });

  it('the events log has the level chips too; an entry that names no level always shows; info has a word and no light', async () => {
    signInAs(ADMIN);
    vi.spyOn(logsApi, 'stream').mockResolvedValue([
      { timestamp: '2026-11-10T14:02:11', level: 'INFO', event: 'chat', message: 'Reply finished' },
      { timestamp: '2026-11-10T14:01:02', level: 'DEBUG', event: 'models', message: 'Cache hit' },
      { timestamp: '2026-11-10T13:58:40', event: 'browser', message: 'No level here' },
    ]);
    renderWithProviders(<LogsPage />);
    fireEvent.click(await screen.findByRole('radio', { name: 'Events' }));
    await screen.findByTestId('logs-table');
    const table = inTable();
    expect(table.queryByText('Cache hit')).toBeNull();
    expect(table.getByText('No level here')).toBeTruthy();
    const info = table.getByText('Reply finished').closest('tr') as HTMLElement;
    expect(info.querySelector('.logs-level-cell .led')).toBeNull();
    expect(info).toHaveTextContent('Info');
    fireEvent.click(screen.getByRole('button', { name: 'Debug' }));
    expect(table.getByText('Cache hit')).toBeTruthy();
  });

  it('shows placeholder rows while loading, then says so when nothing is logged', async () => {
    signInAs(ADMIN);
    let release: (v: unknown[]) => void = () => undefined;
    vi.spyOn(logsApi, 'stream').mockImplementation(
      () => new Promise((resolve) => (release = resolve)),
    );
    renderWithProviders(<LogsPage />);
    expect(screen.getByRole('status', { name: 'Loading the log' })).toBeTruthy();
    release([]);
    expect(await screen.findByText('Nothing logged yet')).toBeTruthy();
  });

  it('a log that cannot be loaded says why and offers to try again', async () => {
    signInAs(ADMIN);
    // A network failure has raw browser text ("Failed to fetch"): the page shows its own plain sentence instead.
    const stream = vi.spyOn(logsApi, 'stream').mockRejectedValue(new TypeError('Failed to fetch'));
    renderWithProviders(<LogsPage />);
    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent(
      'The log could not be loaded. Check your connection and try again.',
    );
    expect(alert).not.toHaveTextContent('Failed to fetch');
    stream.mockResolvedValue(['INFO back']);
    fireEvent.click(screen.getByRole('button', { name: 'Try again' }));
    expect(await screen.findByTestId('logs-table')).toBeTruthy();
  });

  it("a server error on the log page shows the server's own plain message", async () => {
    signInAs(ADMIN);
    vi.spyOn(logsApi, 'stream').mockRejectedValue(
      new ApiError(500, {}, 'Could not read the logs. Try again in a moment.'),
    );
    renderWithProviders(<LogsPage />);
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'The log could not be loaded. Could not read the logs. Try again in a moment.',
    );
  });

  it('the database log waits for a chat id before it asks for rows', async () => {
    signInAs(ADMIN);
    vi.spyOn(logsApi, 'stream').mockResolvedValue([]);
    vi.spyOn(logsApi, 'dbTables').mockResolvedValue({ chat_tables: ['chats'], global_tables: [] });
    const rows = vi.spyOn(logsApi, 'dbRows').mockResolvedValue([{ id: 4, title: 'Fix the test' }]);
    renderWithProviders(<LogsPage />);
    fireEvent.click(await screen.findByRole('radio', { name: 'Database' }));
    expect(screen.getByText('Enter a chat id')).toBeTruthy();
    expect(rows).not.toHaveBeenCalled();
    fireEvent.change(screen.getByLabelText('Chat id'), { target: { value: 'c1' } });
    expect(await screen.findByTestId('logs-table')).toBeTruthy();
    expect(await inTable().findByRole('button', { name: /Fix the test/ })).toBeTruthy();
    expect(rows).toHaveBeenCalledWith('chats', 'c1', 100);
  });
});

describe('LogsPage levels and layout', () => {
  afterEach(() => vi.restoreAllMocks());

  it('every entry has its level as a light and a word, in the table and in the phone list', async () => {
    signInAs(ADMIN);
    vi.spyOn(logsApi, 'stream').mockResolvedValue([
      { timestamp: '2026-11-10T14:01:31', method: 'GET', url: '/a', status: 200 },
      { timestamp: '2026-11-10T14:01:32', method: 'GET', url: '/b', status: 404 },
      { timestamp: '2026-11-10T14:01:33', method: 'GET', url: '/c', status: 500 },
    ]);
    renderWithProviders(<LogsPage />);
    await screen.findByTestId('logs-table');
    const body = within(screen.getByTestId('logs-table')).getAllByRole('row').slice(1);
    expect(body.map((r) => r.querySelector('.logs-level-cell')?.textContent)).toEqual([
      'OK',
      'Warning',
      'Failed',
    ]);
    for (const cell of document.querySelectorAll('.logs-level-cell')) {
      expect(cell.querySelector('.led')).not.toBeNull();
    }
    // the phone's ruled list names the level in words too
    const list = screen.getByRole('list', { name: 'Entries' });
    expect(list).toHaveTextContent('Failed');
    expect(list).toHaveTextContent('Warning');
  });

  it('puts the table in its own scroll box', async () => {
    signInAs(ADMIN);
    vi.spyOn(logsApi, 'stream').mockResolvedValue([{ method: 'GET', url: '/a', status: 200 }]);
    renderWithProviders(<LogsPage />);
    const box = await screen.findByTestId('logs-table');
    expect(box.className).toContain('ui-table-box');
    expect(box.querySelector('table.ui-table')).not.toBeNull();
  });
});
