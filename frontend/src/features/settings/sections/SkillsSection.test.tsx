import { afterEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, screen, waitFor } from '@testing-library/react';
import { renderWithDataRouter, renderWithProviders } from '../../../test/render';
import { LeaveGuardProvider } from '../LeaveGuardProvider';
import { SkillsSection } from './SkillsSection';
import { ApiError } from '../../../api/client';
import { skillsApi } from '../../../api/settings';

const skill = {
  id: 's1',
  name: 'summarise',
  description: 'Short summary',
  instructions: 'Be brief',
};

describe('SkillsSection', () => {
  afterEach(() => vi.restoreAllMocks());

  it('lists skills as /name with description', async () => {
    vi.spyOn(skillsApi, 'list').mockResolvedValue([skill]);
    renderWithProviders(<SkillsSection />);
    expect(await screen.findByText('/summarise')).toBeTruthy();
    expect(screen.getByText('Short summary')).toBeTruthy();
    expect(screen.getByText('Type a skill’s /name in the message box to run it.')).toBeTruthy();
  });

  it('shows the empty-state copy', async () => {
    vi.spyOn(skillsApi, 'list').mockResolvedValue([]);
    renderWithProviders(<SkillsSection />);
    expect(await screen.findByText(/No skills yet/)).toBeTruthy();
  });

  it('requires name, description and instructions before saving', async () => {
    vi.spyOn(skillsApi, 'list').mockResolvedValue([]);
    const create = vi.spyOn(skillsApi, 'create');
    renderWithProviders(<SkillsSection />);
    fireEvent.click(await screen.findByRole('button', { name: 'New skill' }));
    // Save stays disabled until name, description and instructions are all set.
    expect((screen.getByRole('button', { name: 'Save' }) as HTMLButtonElement).disabled).toBe(true);
    expect(create).not.toHaveBeenCalled();
  });

  it('a missing description alone blocks the save (N7)', async () => {
    vi.spyOn(skillsApi, 'list').mockResolvedValue([]);
    const create = vi.spyOn(skillsApi, 'create');
    renderWithProviders(<SkillsSection />);
    fireEvent.click(await screen.findByRole('button', { name: 'New skill' }));
    fireEvent.change(screen.getByRole('textbox', { name: /Name/ }), {
      target: { value: 'review' },
    });
    fireEvent.change(screen.getByRole('textbox', { name: /Instructions/ }), {
      target: { value: 'check code' },
    });
    expect((screen.getByRole('button', { name: 'Save' }) as HTMLButtonElement).disabled).toBe(true);
    expect(create).not.toHaveBeenCalled();
  });

  it('creates a skill with trimmed fields', async () => {
    vi.spyOn(skillsApi, 'list').mockResolvedValue([]);
    const create = vi.spyOn(skillsApi, 'create').mockResolvedValue(new Response(null) as never);
    renderWithProviders(<SkillsSection />);
    fireEvent.click(await screen.findByRole('button', { name: 'New skill' }));
    fireEvent.change(screen.getByRole('textbox', { name: /Name/ }), {
      target: { value: ' review ' },
    });
    fireEvent.change(screen.getByRole('textbox', { name: /Description/ }), {
      target: { value: ' Reviews code ' },
    });
    fireEvent.change(screen.getByRole('textbox', { name: /Instructions/ }), {
      target: { value: ' check code ' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() =>
      expect(create).toHaveBeenCalledWith({
        name: 'review',
        description: 'Reviews code',
        instructions: 'check code',
      }),
    );
  });

  it('editing calls update with the id and surfaces a server failure', async () => {
    vi.spyOn(skillsApi, 'list').mockResolvedValue([skill]);
    const update = vi
      .spyOn(skillsApi, 'update')
      .mockRejectedValue(new ApiError(409, null, 'name taken'));
    renderWithProviders(<SkillsSection />);
    fireEvent.click(await screen.findByRole('button', { name: /^\/summarise\b/ }));
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'The skill could not be saved: name taken. Try again.',
    );
    expect(update).toHaveBeenCalledWith('s1', expect.objectContaining({ name: 'summarise' }));
  });
});

describe('SkillsSection delete', () => {
  afterEach(() => vi.restoreAllMocks());

  it('Delete is in the form, asks first, then removes the skill and closes the form', async () => {
    vi.spyOn(skillsApi, 'list').mockResolvedValue([skill]);
    const remove = vi.spyOn(skillsApi, 'remove').mockResolvedValue(new Response(null) as never);
    renderWithProviders(<SkillsSection />);
    fireEvent.click(await screen.findByRole('button', { name: /^\/summarise\b/ }));
    fireEvent.click(screen.getByRole('button', { name: 'Delete' }));
    expect(remove).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: 'Delete skill' }));
    await waitFor(() => expect(remove).toHaveBeenCalledWith('s1'));
    await waitFor(() => expect(screen.queryByRole('group', { name: 'Edit skill' })).toBeNull());
  });
});

describe('SkillsSection search', () => {
  afterEach(() => vi.restoreAllMocks());
  const two = [
    { id: 's1', name: 'summarise', description: 'Short summary', instructions: 'x' },
    { id: 's2', name: 'translate', description: 'Translate to French', instructions: 'y' },
  ];

  it('matches the name or the description', async () => {
    vi.spyOn(skillsApi, 'list').mockResolvedValue(two);
    renderWithProviders(<SkillsSection />);
    await screen.findByText('/summarise');
    fireEvent.change(screen.getByLabelText('Search skills'), { target: { value: 'french' } });
    expect(screen.queryByText('/summarise')).toBeNull();
    expect(screen.getByText('/translate')).toBeTruthy();
  });

  it('says so for a query with no result', async () => {
    vi.spyOn(skillsApi, 'list').mockResolvedValue(two);
    renderWithProviders(<SkillsSection />);
    await screen.findByText('/summarise');
    fireEvent.change(screen.getByLabelText('Search skills'), {
      target: { value: 'nothing like this' },
    });
    expect(screen.getByText('Nothing matches.')).toBeTruthy();
  });
});

describe('SkillsSection leaving a changed form', () => {
  afterEach(() => vi.restoreAllMocks());
  const open = async () => {
    vi.spyOn(skillsApi, 'list').mockResolvedValue([skill]);
    renderWithDataRouter(
      <LeaveGuardProvider>
        <SkillsSection />
      </LeaveGuardProvider>,
    );
    fireEvent.click(await screen.findByRole('button', { name: /^\/summarise\b/ }));
  };

  it('an untouched form closes without asking', async () => {
    await open();
    fireEvent.click(screen.getByRole('button', { name: 'Cancel' }));
    expect(screen.queryByRole('dialog', { name: 'Discard your changes?' })).toBeNull();
    expect(screen.queryByRole('group', { name: 'Edit skill' })).toBeNull();
  });

  it('a changed description asks first', async () => {
    await open();
    fireEvent.change(screen.getByRole('textbox', { name: /Description/ }), {
      target: { value: 'Something else' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Cancel' }));
    expect(await screen.findByRole('dialog', { name: 'Discard your changes?' })).toBeTruthy();
  });
});
