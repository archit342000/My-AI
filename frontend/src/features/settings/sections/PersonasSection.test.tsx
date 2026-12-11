import { afterEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, screen, waitFor, within } from '@testing-library/react';
import { renderWithDataRouter, renderWithProviders } from '../../../test/render';
import { LeaveGuardProvider } from '../LeaveGuardProvider';
import { PersonasSection } from './PersonasSection';
import { personasApi } from '../../../api/settings';
import { ApiError } from '../../../api/client';

const persona = {
  id: 'p1',
  name: 'Coach',
  content: 'Encourage the user',
  is_default: 1,
  research_mode: 0,
  file_system_mode: 0,
  browsing_mode: 0,
  git_mode: 0,
};

describe('PersonasSection', () => {
  afterEach(() => vi.restoreAllMocks());

  it('marks the default persona and previews its instructions', async () => {
    vi.spyOn(personasApi, 'list').mockResolvedValue([persona]);
    renderWithProviders(<PersonasSection />);
    expect(await screen.findByText('Coach')).toBeTruthy();
    expect(screen.getByText('Default')).toBeTruthy();
    expect(screen.getByText('Encourage the user')).toBeTruthy();
  });

  it('requires a name and instructions', async () => {
    vi.spyOn(personasApi, 'list').mockResolvedValue([]);
    const create = vi.spyOn(personasApi, 'create');
    renderWithProviders(<PersonasSection />);
    fireEvent.click(await screen.findByRole('button', { name: 'New persona' }));
    // Save stays disabled until the form is valid, so nothing can be submitted.
    expect((screen.getByRole('button', { name: 'Save' }) as HTMLButtonElement).disabled).toBe(true);
    expect(create).not.toHaveBeenCalled();
  });

  it('creates a persona with mode flags set by the toggles', async () => {
    vi.spyOn(personasApi, 'list').mockResolvedValue([]);
    const create = vi.spyOn(personasApi, 'create').mockResolvedValue(new Response(null) as never);
    renderWithProviders(<PersonasSection />);
    fireEvent.click(await screen.findByRole('button', { name: 'New persona' }));
    fireEvent.change(screen.getByRole('textbox', { name: /Name/ }), {
      target: { value: 'Analyst' },
    });
    fireEvent.change(screen.getByRole('textbox', { name: /Instructions/ }), {
      target: { value: 'Be rigorous' },
    });
    fireEvent.click(screen.getByRole('switch', { name: 'Research mode' }));
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(create).toHaveBeenCalled());
    expect(create.mock.calls[0]?.[0]).toMatchObject({
      name: 'Analyst',
      content: 'Be rigorous',
      research_mode: 1,
      is_default: 0,
    });
    const body: unknown = create.mock.calls[0]?.[0];
    expect(body).not.toHaveProperty('git_mode');
  });

  it('editing sends only the fields the server stores, even if the row carries more', async () => {
    vi.spyOn(personasApi, 'list').mockResolvedValue([
      { ...persona, git_mode: 1, extra_runtime_field: 'x' } as never,
    ]);
    const update = vi.spyOn(personasApi, 'update').mockResolvedValue(new Response(null) as never);
    renderWithProviders(<PersonasSection />);
    fireEvent.click(await screen.findByRole('button', { name: /^Coach\b/ }));
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(update).toHaveBeenCalled());
    const body = update.mock.calls[0]?.[1] as Record<string, unknown>;
    expect(Object.keys(body).sort()).toEqual([
      'browsing_mode',
      'content',
      'file_system_mode',
      'is_default',
      'name',
      'research_mode',
    ]);
  });

  it('offers only the flags the server stores', async () => {
    vi.spyOn(personasApi, 'list').mockResolvedValue([]);
    renderWithProviders(<PersonasSection />);
    fireEvent.click(await screen.findByRole('button', { name: 'New persona' }));
    expect(screen.queryByRole('switch', { name: 'Git mode' })).toBeNull();
    expect(screen.queryByRole('switch', { name: /Code execution/i })).toBeNull();
    for (const name of ['Default persona', 'Research mode', 'File system mode', 'Browsing mode']) {
      expect(screen.getByRole('switch', { name })).toBeTruthy();
    }
  });

  it('a duplicate persona name shows the server message inline (N10)', async () => {
    vi.spyOn(personasApi, 'list').mockResolvedValue([]);
    vi.spyOn(personasApi, 'create').mockRejectedValue(
      new ApiError(409, null, "A persona named 'Analyst' already exists."),
    );
    renderWithProviders(<PersonasSection />);
    fireEvent.click(await screen.findByRole('button', { name: 'New persona' }));
    fireEvent.change(screen.getByRole('textbox', { name: /Name/ }), {
      target: { value: 'Analyst' },
    });
    fireEvent.change(screen.getByRole('textbox', { name: /Instructions/ }), {
      target: { value: 'Be rigorous' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    expect(await screen.findByRole('alert')).toHaveTextContent(
      "The persona could not be saved: A persona named 'Analyst' already exists. Try again.",
    );
  });

  it('editing keeps existing flags and updates by id', async () => {
    vi.spyOn(personasApi, 'list').mockResolvedValue([persona]);
    const update = vi.spyOn(personasApi, 'update').mockResolvedValue(new Response(null) as never);
    renderWithProviders(<PersonasSection />);
    fireEvent.click(await screen.findByRole('button', { name: /^Coach\b/ }));
    expect(
      (screen.getByRole('switch', { name: 'Default persona' }) as HTMLElement).getAttribute(
        'aria-checked',
      ),
    ).toBe('true');
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() =>
      expect(update).toHaveBeenCalledWith(
        'p1',
        expect.objectContaining({ name: 'Coach', is_default: 1 }),
      ),
    );
  });

  it('deleting a persona calls the API after confirmation', async () => {
    vi.spyOn(personasApi, 'list').mockResolvedValue([persona]);
    const remove = vi.spyOn(personasApi, 'remove').mockResolvedValue(new Response(null) as never);
    renderWithProviders(<PersonasSection />);
    // The row opens its form; Delete is in the form and asks first.
    fireEvent.click(await screen.findByRole('button', { name: /^Coach\b/ }));
    expect(screen.queryByRole('button', { name: 'Delete Coach' })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Delete' }));
    fireEvent.click(screen.getByRole('button', { name: 'Delete persona' }));
    await waitFor(() => expect(remove).toHaveBeenCalledWith('p1'));
  });
});

describe('PersonasSection leaving a changed form', () => {
  afterEach(() => vi.restoreAllMocks());
  const open = async () => {
    vi.spyOn(personasApi, 'list').mockResolvedValue([persona]);
    renderWithDataRouter(
      <LeaveGuardProvider>
        <PersonasSection />
      </LeaveGuardProvider>,
    );
    fireEvent.click(await screen.findByRole('button', { name: /^Coach\b/ }));
  };
  const question = () => screen.queryByRole('dialog', { name: 'Discard your changes?' });

  it('an untouched form closes without asking', async () => {
    await open();
    fireEvent.click(screen.getByRole('button', { name: 'Cancel' }));
    expect(question()).toBeNull();
    expect(screen.queryByRole('group', { name: 'Edit persona' })).toBeNull();
  });

  it('a changed name or a switched flag asks first, and changing it back does not', async () => {
    await open();
    const name = screen.getByRole('textbox', { name: /Name/ });
    fireEvent.change(name, { target: { value: 'Coach 2' } });
    fireEvent.click(screen.getByRole('button', { name: 'Cancel' }));
    expect(await screen.findByRole('dialog', { name: 'Discard your changes?' })).toBeTruthy();
    fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Cancel' }));
    await waitFor(() => expect(question()).toBeNull());
    fireEvent.change(name, { target: { value: 'Coach' } });
    fireEvent.click(screen.getByRole('switch', { name: 'Research mode' }));
    fireEvent.click(screen.getByRole('button', { name: 'Cancel' }));
    expect(await screen.findByRole('dialog', { name: 'Discard your changes?' })).toBeTruthy();
  });
});
