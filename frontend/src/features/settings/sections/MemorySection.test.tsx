import { afterEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, screen, waitFor, within } from '@testing-library/react';
import { renderWithDataRouter, renderWithProviders } from '../../../test/render';
import { LeaveGuardProvider } from '../LeaveGuardProvider';
import { MemorySection } from './MemorySection';
import { preferencesApi } from '../../../api/settings';
import { ApiError } from '../../../api/client';
import { useToastStore } from '@archit342000/console-react';

const prefs = [{ id: 'p1', content: 'Use metric units', tag: 'units', timestamp: 1 }];

describe('MemorySection', () => {
  afterEach(() => vi.restoreAllMocks());

  it('lists saved preferences with their tag', async () => {
    vi.spyOn(preferencesApi, 'list').mockResolvedValue(prefs);
    renderWithProviders(<MemorySection />);
    expect(await screen.findByText('Use metric units')).toBeTruthy();
    expect(screen.getByText('Units')).toBeTruthy();
  });

  it('a row says when it was saved, and says nothing without a date', async () => {
    vi.spyOn(preferencesApi, 'list').mockResolvedValue([
      { id: 'a', content: 'Dated', tag: 'units', timestamp: Date.UTC(2020, 11, 2, 12) / 1000 },
      { id: 'b', content: 'Undated', tag: 'units', timestamp: Number.NaN },
    ]);
    renderWithProviders(<MemorySection />);
    expect(await screen.findByText('Saved 2 Dec 2020')).toBeTruthy();
    expect(screen.getAllByText(/^Saved /)).toHaveLength(1);
  });

  it('shows the empty-state copy when nothing is saved', async () => {
    vi.spyOn(preferencesApi, 'list').mockResolvedValue([]);
    renderWithProviders(<MemorySection />);
    expect(await screen.findByText(/Nothing saved yet/)).toBeTruthy();
  });

  it('adding a preference creates it with trimmed content and default tag', async () => {
    vi.spyOn(preferencesApi, 'list').mockResolvedValue([]);
    const create = vi
      .spyOn(preferencesApi, 'create')
      .mockResolvedValue(new Response(null) as never);
    renderWithProviders(<MemorySection />);
    fireEvent.click(await screen.findByRole('button', { name: 'New memory' }));
    fireEvent.change(screen.getByRole('textbox', { name: /Preference/ }), {
      target: { value: '  Be concise  ' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() =>
      expect(create).toHaveBeenCalledWith({ content: 'Be concise', tag: 'preference' }),
    );
  });

  it('a blank preference is not saved', async () => {
    vi.spyOn(preferencesApi, 'list').mockResolvedValue([]);
    const create = vi.spyOn(preferencesApi, 'create');
    renderWithProviders(<MemorySection />);
    fireEvent.click(await screen.findByRole('button', { name: 'New memory' }));
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await new Promise((r) => setTimeout(r, 20));
    expect(create).not.toHaveBeenCalled();
  });

  it('editing updates the existing preference', async () => {
    vi.spyOn(preferencesApi, 'list').mockResolvedValue(prefs);
    const update = vi
      .spyOn(preferencesApi, 'update')
      .mockResolvedValue(new Response(null) as never);
    renderWithProviders(<MemorySection />);
    fireEvent.click(await screen.findByRole('button', { name: 'Edit Use metric units' }));
    fireEvent.change(screen.getByRole('textbox', { name: /Tag/ }), { target: { value: 'style' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() =>
      expect(update).toHaveBeenCalledWith('p1', { content: 'Use metric units', tag: 'style' }),
    );
  });

  it('the bin turns the row into the question, with no pop-up, and removing asks nothing more', async () => {
    vi.spyOn(preferencesApi, 'list').mockResolvedValue(prefs);
    const remove = vi
      .spyOn(preferencesApi, 'remove')
      .mockResolvedValue(new Response(null) as never);
    renderWithProviders(<MemorySection />);
    fireEvent.click(await screen.findByRole('button', { name: 'Remove Use metric units' }));
    expect(screen.queryByRole('dialog')).toBeNull();
    expect(remove).not.toHaveBeenCalled();
    const question = screen.getByRole('group', { name: /^Remove "Use metric units"\?/ });
    expect(question).toHaveTextContent('This cannot be undone.');
    fireEvent.click(within(question).getByRole('button', { name: 'Remove memory' }));
    await waitFor(() => expect(remove).toHaveBeenCalledWith('p1'));
  });

  it('Keep leaves the memory as it was', async () => {
    vi.spyOn(preferencesApi, 'list').mockResolvedValue(prefs);
    const remove = vi.spyOn(preferencesApi, 'remove');
    renderWithProviders(<MemorySection />);
    fireEvent.click(await screen.findByRole('button', { name: 'Remove Use metric units' }));
    fireEvent.click(screen.getByRole('button', { name: 'Keep' }));
    expect(screen.getByText('Use metric units')).toBeTruthy();
    expect(remove).not.toHaveBeenCalled();
  });

  it('a failed delete tells the user (N6)', async () => {
    vi.spyOn(preferencesApi, 'list').mockResolvedValue(prefs);
    vi.spyOn(preferencesApi, 'remove').mockRejectedValue(new Error('server 500'));
    renderWithProviders(<MemorySection />);
    useToastStore.setState({ toasts: [] });
    fireEvent.click(await screen.findByRole('button', { name: 'Remove Use metric units' }));
    fireEvent.click(screen.getByRole('button', { name: 'Remove memory' }));
    await waitFor(
      () =>
        expect(useToastStore.getState().toasts.map((t) => t.message)).toContain(
          'The memory could not be removed. Try again.',
        ),
      { timeout: 500 },
    );
  });
});

describe('MemorySection search, filter and sort', () => {
  afterEach(() => vi.restoreAllMocks());
  const many = [
    { id: 'a', content: 'Answer in British English', tag: 'preference', timestamp: 100 },
    { id: 'b', content: 'The project is called Atlas', tag: 'project', timestamp: 300 },
    { id: 'c', content: 'Use metric units', tag: 'preference', timestamp: 200 },
  ];
  const rows = () => Array.from(document.querySelectorAll('.crud-clamp')).map((e) => e.textContent);

  it('typing in the search narrows the rows', async () => {
    vi.spyOn(preferencesApi, 'list').mockResolvedValue(many);
    renderWithProviders(<MemorySection />);
    await screen.findByText('Use metric units');
    fireEvent.change(screen.getByLabelText('Search memory'), { target: { value: 'atlas' } });
    expect(rows()).toEqual(['The project is called Atlas']);
  });

  it('the tag filter keeps one tag and the sort changes the order', async () => {
    vi.spyOn(preferencesApi, 'list').mockResolvedValue(many);
    renderWithProviders(<MemorySection />);
    await screen.findByText('Use metric units');
    expect(rows()).toEqual([
      'The project is called Atlas',
      'Use metric units',
      'Answer in British English',
    ]); // newest first
    fireEvent.click(screen.getByRole('combobox', { name: 'Order' }));
    fireEvent.click(screen.getByRole('option', { name: 'Oldest first' }));
    expect(rows()).toEqual([
      'Answer in British English',
      'Use metric units',
      'The project is called Atlas',
    ]);
    fireEvent.click(screen.getByRole('combobox', { name: 'Filter by tag' }));
    fireEvent.click(screen.getByRole('option', { name: 'Project' }));
    expect(rows()).toEqual(['The project is called Atlas']);
  });

  it('a query with no result says so and a new one can still be added', async () => {
    vi.spyOn(preferencesApi, 'list').mockResolvedValue(many);
    renderWithProviders(<MemorySection />);
    await screen.findByText('Use metric units');
    fireEvent.change(screen.getByLabelText('Search memory'), { target: { value: 'zzz' } });
    expect(screen.getByText('Nothing matches.')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'New memory' }));
    expect(screen.getByRole('group', { name: 'New memory' })).toBeTruthy();
  });

  it('Reset memory confirms, then forgets everything', async () => {
    vi.spyOn(preferencesApi, 'list').mockResolvedValue(many);
    const reset = vi.spyOn(preferencesApi, 'reset').mockResolvedValue(new Response(null) as never);
    renderWithProviders(<MemorySection />);
    await screen.findByText('Use metric units');
    fireEvent.click(screen.getByRole('button', { name: 'Reset memory' }));
    expect(reset).not.toHaveBeenCalled();
    expect(screen.getByRole('dialog', { name: 'Reset memory?' })).toHaveTextContent(
      'Everything saved in memory will be forgotten. This cannot be undone.',
    );
    fireEvent.click(
      within(screen.getByRole('dialog', { name: 'Reset memory?' })).getByRole('button', {
        name: 'Reset memory',
      }),
    );
    await waitFor(() => expect(reset).toHaveBeenCalled());
    await waitFor(() =>
      expect(useToastStore.getState().toasts.some((t) => t.message === 'Memory reset')).toBe(true),
    );
  });

  it('a reset that fails says why', async () => {
    vi.spyOn(preferencesApi, 'list').mockResolvedValue(many);
    vi.spyOn(preferencesApi, 'reset').mockRejectedValue(new ApiError(500, null, 'not now'));
    renderWithProviders(<MemorySection />);
    await screen.findByText('Use metric units');
    fireEvent.click(screen.getByRole('button', { name: 'Reset memory' }));
    fireEvent.click(
      within(screen.getByRole('dialog', { name: 'Reset memory?' })).getByRole('button', {
        name: 'Reset memory',
      }),
    );
    await waitFor(() =>
      expect(
        useToastStore
          .getState()
          .toasts.some((t) => t.message === 'The memory could not be reset: not now. Try again.'),
      ).toBe(true),
    );
  });
});

describe('MemorySection leaving a changed form', () => {
  afterEach(() => vi.restoreAllMocks());
  const open = async () => {
    vi.spyOn(preferencesApi, 'list').mockResolvedValue(prefs);
    renderWithDataRouter(
      <LeaveGuardProvider>
        <MemorySection />
      </LeaveGuardProvider>,
    );
    fireEvent.click(await screen.findByRole('button', { name: 'Edit Use metric units' }));
  };

  it('an untouched form closes without asking', async () => {
    await open();
    fireEvent.click(screen.getByRole('button', { name: 'Cancel' }));
    expect(screen.queryByRole('dialog', { name: 'Discard your changes?' })).toBeNull();
  });

  it('a changed tag asks first', async () => {
    await open();
    fireEvent.change(screen.getByRole('textbox', { name: /Tag/ }), { target: { value: 'style' } });
    fireEvent.click(screen.getByRole('button', { name: 'Cancel' }));
    expect(await screen.findByRole('dialog', { name: 'Discard your changes?' })).toBeTruthy();
  });

  it('Reset memory asks first when a form holds changes, because the list starts afresh', async () => {
    await open();
    fireEvent.change(screen.getByRole('textbox', { name: /Tag/ }), { target: { value: 'style' } });
    fireEvent.click(screen.getByRole('button', { name: 'Reset memory' }));
    expect(await screen.findByRole('dialog', { name: 'Discard your changes?' })).toBeTruthy();
    expect(screen.queryByRole('dialog', { name: 'Reset memory?' })).toBeNull();
  });

  it('a failed save shows what happened and what to do, above the buttons', async () => {
    vi.spyOn(preferencesApi, 'update').mockRejectedValue(new ApiError(500, null, 'disk full'));
    await open();
    fireEvent.change(screen.getByRole('textbox', { name: /Tag/ }), { target: { value: 'style' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'The memory could not be saved: disk full. Try again.',
    );
  });

  it('a new memory with text in it asks first', async () => {
    vi.spyOn(preferencesApi, 'list').mockResolvedValue(prefs);
    renderWithDataRouter(
      <LeaveGuardProvider>
        <MemorySection />
      </LeaveGuardProvider>,
    );
    fireEvent.click(await screen.findByRole('button', { name: 'New memory' }));
    fireEvent.change(screen.getByRole('textbox', { name: /Preference/ }), {
      target: { value: 'Something to keep' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Cancel' }));
    expect(await screen.findByRole('dialog', { name: 'Discard your changes?' })).toBeTruthy();
  });

  it('a form open on a memory goes away when memory is reset', async () => {
    vi.spyOn(preferencesApi, 'reset').mockResolvedValue(new Response(null) as never);
    await open();
    expect(screen.getByRole('group', { name: 'Edit memory' })).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Reset memory' }));
    fireEvent.click(
      within(screen.getByRole('dialog', { name: 'Reset memory?' })).getByRole('button', {
        name: 'Reset memory',
      }),
    );
    await waitFor(() => expect(screen.queryByRole('group', { name: 'Edit memory' })).toBeNull());
  });
});
