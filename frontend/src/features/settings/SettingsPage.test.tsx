import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { useLocation, useNavigationType } from 'react-router';
import { Modal } from '@archit342000/console-react';
import { useState } from 'react';
import { devicesApi } from '../../api/devices';
import { providersApi } from '../../api/providers';
import { modelsApi, personasApi, preferencesApi, settingsApi, skillsApi } from '../../api/settings';
import { markSaved, resetSaveLight, useSaveLight } from '../../lib/save-light';
import { ADMIN, USER, signInAs } from '../../test/roles';
import { renderWithDataRouter } from '../../test/render';
import { resetViewport, setPhone } from '../../test/viewport';
import { SettingsPage } from './SettingsPage';
import { sectionFromSearch, searchWithSection, useOpenSettings } from './settings-nav';
import { makeModel, makeProvider } from '../../test/providers';

/** A page with a button that opens the settings, and the settings page over it when the address says so. */
function Under() {
  const location = useLocation();
  const how = useNavigationType();
  const open = useOpenSettings();
  return (
    <div>
      <p>the page beneath</p>
      <button onClick={() => open('system')}>open system</button>
      <button onClick={() => open('list')}>open list</button>
      <output data-testid="address">{location.pathname + location.search}</output>
      <output data-testid="how">{how}</output>
      {sectionFromSearch(location.search) ? <SettingsPage /> : null}
    </div>
  );
}

function renderAt(entry: string) {
  return renderWithDataRouter(<Under />, { route: entry });
}
/** How the last move was made: PUSH adds a step to go back over, REPLACE does not. */
const how = () => screen.getByTestId('how').textContent;
const address = () => screen.getByTestId('address').textContent;
const list = () => within(screen.getByRole('navigation', { name: 'Settings sections' }));

describe('settings addresses', () => {
  it('reads the part from the address; an unknown one opens at Chat; none means closed', () => {
    expect(sectionFromSearch('?settings=models')).toBe('models');
    expect(sectionFromSearch('?settings=nonsense')).toBe('chat');
    expect(sectionFromSearch('?settings=')).toBe('chat');
    expect(sectionFromSearch('?other=1')).toBeNull();
  });

  it('adds, changes and removes the part while keeping the rest of the address', () => {
    expect(searchWithSection('', 'skills')).toBe('?settings=skills');
    expect(searchWithSection('?a=1&settings=chat', 'system')).toBe('?a=1&settings=system');
    expect(searchWithSection('?a=1&settings=chat', null)).toBe('?a=1');
    expect(searchWithSection('?settings=chat', null)).toBe('');
  });
});

describe('SettingsPage', () => {
  beforeEach(() => {
    signInAs(ADMIN);
    resetSaveLight();
    vi.spyOn(modelsApi, 'list').mockResolvedValue([]);
    vi.spyOn(providersApi, 'list').mockResolvedValue([]);
    vi.spyOn(personasApi, 'list').mockResolvedValue([]);
    vi.spyOn(skillsApi, 'list').mockResolvedValue([]);
    vi.spyOn(preferencesApi, 'list').mockResolvedValue([]);
    vi.spyOn(devicesApi, 'list').mockResolvedValue([]);
    vi.spyOn(settingsApi, 'getAgents').mockResolvedValue({});
    vi.spyOn(settingsApi, 'getBrowser').mockResolvedValue({ stealth_level: 'minimal' });
    vi.spyOn(settingsApi, 'getSystem').mockResolvedValue({
      code_runner_timeout: 30,
      code_runner_memory_limit: '512M',
      code_runner_cpu_limit: '1',
      code_runner_max_output_size: 65536,
    });
    vi.spyOn(settingsApi, 'version').mockResolvedValue({ version: '9.9.9' });
  });
  afterEach(() => vi.restoreAllMocks());

  it('marks the page while it is open, so the panels beside it step aside, and clears the mark after', () => {
    const { unmount } = renderAt('/?settings=chat');
    expect(document.documentElement.dataset.settings).toBe('open');
    unmount();
    expect(document.documentElement.dataset.settings).toBeUndefined();
  });

  it('is a page with Back, its nine parts listed and all in one column', () => {
    renderAt('/chat/c1?settings=chat');
    const page = screen.getByRole('region', { name: 'Settings' });
    expect(within(page).getByRole('heading', { level: 1, name: 'Settings' })).toBeTruthy();
    expect(within(page).getByRole('button', { name: 'Back' }).textContent).toBe('Back');
    expect(page.querySelector('.set-rule')).toBeTruthy();
    const names = [
      'Chat',
      'Models',
      'Providers',
      'Personas',
      'Skills',
      'Memory',
      'Signed-in devices',
      'Agents',
      'System',
    ];
    expect(
      list()
        .getAllByRole('button')
        .map((b) => b.textContent),
    ).toEqual(names);
    expect(
      within(page)
        .getAllByRole('heading', { level: 2 })
        .map((h) => h.textContent),
    ).toEqual(names);
    expect(screen.queryByRole('dialog')).toBeNull(); // a page, not a pop-up
  });

  it("a user gets six parts: models, providers and agents are the admin's, and their data is never asked for", async () => {
    signInAs(USER);
    renderAt('/?settings=models'); // asks for a part that is not theirs: opens at Chat
    expect(
      list()
        .getAllByRole('button')
        .map((b) => b.textContent),
    ).toEqual(['Chat', 'Personas', 'Skills', 'Memory', 'Signed-in devices', 'System']);
    expect(list().getByRole('button', { name: 'Chat' }).getAttribute('aria-current')).toBe('true');
    await screen.findByText(/Version 9\.9\.9/);
    expect(providersApi.list).not.toHaveBeenCalled();
    expect(settingsApi.getAgents).not.toHaveBeenCalled();
    expect(settingsApi.getBrowser).not.toHaveBeenCalled();
    expect(settingsApi.getSystem).not.toHaveBeenCalled();
  });

  it('opens at the part the address names, and the list moves the address without adding steps', () => {
    renderAt('/chat/c1?settings=system');
    expect(list().getByRole('button', { name: 'System' }).getAttribute('aria-current')).toBe(
      'true',
    );
    fireEvent.click(list().getByRole('button', { name: 'Skills' }));
    expect(address()).toBe('/chat/c1?settings=skills');
    expect(list().getByRole('button', { name: 'Skills' }).getAttribute('aria-current')).toBe(
      'true',
    );
    expect(how()).toBe('REPLACE');
  });

  it('opened from the page beneath, Back returns to it exactly', async () => {
    renderAt('/chat/c1?keep=1');
    fireEvent.click(screen.getByRole('button', { name: 'open system' }));
    expect(address()).toBe('/chat/c1?keep=1&settings=system');
    expect(how()).toBe('PUSH');
    expect(screen.getByText('the page beneath')).toBeTruthy(); // still there underneath
    fireEvent.click(list().getByRole('button', { name: 'Memory' }));
    fireEvent.click(screen.getByRole('button', { name: 'Back' }));
    await waitFor(() => expect(address()).toBe('/chat/c1?keep=1'));
    expect(screen.queryByRole('region', { name: 'Settings' })).toBeNull();
  });

  it('reached by its address, Back just closes it', async () => {
    renderAt('/?settings=memory');
    fireEvent.click(screen.getByRole('button', { name: 'Back' }));
    await waitFor(() => expect(address()).toBe('/'));
  });

  it('Escape leaves the page', async () => {
    renderAt('/?settings=chat');
    fireEvent.keyDown(document, { key: 'Escape' });
    await waitFor(() => expect(screen.queryByRole('region', { name: 'Settings' })).toBeNull());
  });

  it('Escape closes a pop-up over Settings first, then Settings: one layer at a time, newest first', async () => {
    function PopUp() {
      const [open, setOpen] = useState(true);
      return (
        <Modal open={open} onClose={() => setOpen(false)} title="A pop-up">
          <p>over the settings</p>
        </Modal>
      );
    }
    renderAt('/?settings=chat');
    const settings = () => screen.queryByRole('region', { name: 'Settings' });
    expect(settings()).not.toBeNull();
    render(<PopUp />);
    expect(screen.getByRole('dialog', { name: 'A pop-up' })).toBeTruthy();

    fireEvent.keyDown(document, { key: 'Escape' });
    await waitFor(() => expect(screen.queryByRole('dialog', { name: 'A pop-up' })).toBeNull());
    expect(settings()).not.toBeNull();

    fireEvent.keyDown(document, { key: 'Escape' });
    await waitFor(() => expect(settings()).toBeNull());
  });

  it('Escape with a changed form asks first; Keep editing stays, Discard changes leaves', async () => {
    renderAt('/?settings=personas');
    fireEvent.click(await screen.findByRole('button', { name: 'New persona' }));
    fireEvent.change(screen.getByRole('textbox', { name: /Name/ }), { target: { value: 'Draft' } });
    fireEvent.keyDown(document, { key: 'Escape' });
    const question = await screen.findByRole('dialog', { name: 'Discard your changes?' });
    fireEvent.click(within(question).getByRole('button', { name: 'Cancel' }));
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    expect(screen.getByRole('region', { name: 'Settings' })).toBeTruthy();
    await new Promise((r) => setTimeout(r, 350)); // a second move within 300 ms is ignored on purpose
    fireEvent.keyDown(document, { key: 'Escape' });
    fireEvent.click(
      within(await screen.findByRole('dialog', { name: 'Discard your changes?' })).getByRole(
        'button',
        { name: 'Discard changes' },
      ),
    );
    await waitFor(() => expect(screen.queryByRole('region', { name: 'Settings' })).toBeNull());
  });

  it('the light in the header shows nothing at first and Saved once something was changed', async () => {
    renderAt('/?settings=chat');
    const head = screen.getByRole('heading', { level: 1, name: 'Settings' })
      .parentElement as HTMLElement;
    expect(within(head).queryByRole('status')).toBeNull();
    markSaved();
    expect(await within(head).findByRole('status')).toHaveTextContent('Saved');
  });
});

describe('SettingsPage on a phone', () => {
  beforeEach(() => {
    signInAs(ADMIN);
    resetSaveLight();
    setPhone(true);
    vi.spyOn(modelsApi, 'list').mockResolvedValue([]);
    vi.spyOn(providersApi, 'list').mockResolvedValue([]);
    vi.spyOn(personasApi, 'list').mockResolvedValue([]);
    vi.spyOn(skillsApi, 'list').mockResolvedValue([]);
    vi.spyOn(preferencesApi, 'list').mockResolvedValue([]);
    vi.spyOn(devicesApi, 'list').mockResolvedValue([]);
    vi.spyOn(settingsApi, 'getAgents').mockResolvedValue({});
    vi.spyOn(settingsApi, 'getBrowser').mockResolvedValue({ stealth_level: 'minimal' });
    vi.spyOn(settingsApi, 'getSystem').mockResolvedValue({
      code_runner_timeout: 30,
      code_runner_memory_limit: '512M',
      code_runner_cpu_limit: '1',
      code_runner_max_output_size: 65536,
    });
    vi.spyOn(settingsApi, 'version').mockResolvedValue({ version: '9.9.9' });
  });
  afterEach(() => {
    vi.restoreAllMocks();
    resetViewport();
  });
  const names = [
    'Chat',
    'Models',
    'Providers',
    'Personas',
    'Skills',
    'Memory',
    'Signed-in devices',
    'Agents',
    'System',
  ];
  const page = () => screen.getByRole('region', { name: 'Settings' });
  const rows = () => within(page()).getByRole('list', { name: 'Settings sections' });

  it('opens on a list of the nine parts, with the help line, no tabs and no part loaded', () => {
    renderAt('/?settings=list');
    expect(within(page()).getByRole('heading', { level: 1, name: 'Settings' })).toBeTruthy();
    expect(screen.queryByRole('navigation', { name: 'Settings sections' })).toBeNull();
    expect(
      within(rows())
        .getAllByRole('button')
        .map((b) => b.textContent),
    ).toEqual(names);
    expect(screen.getByText(/Changes are kept straight away/)).toBeTruthy();
    expect(within(page()).queryByRole('heading', { level: 2 })).toBeNull();
    expect(providersApi.list).not.toHaveBeenCalled();
    expect(screen.queryByRole('button', { name: 'Back' })).toBeTruthy();
  });

  it('a form is a screen of its own: its name in the top bar, Back and Escape close it, not the part', async () => {
    renderAt('/?settings=personas');
    fireEvent.click(await screen.findByRole('button', { name: 'New persona' }));
    expect(within(page()).getByRole('heading', { level: 1, name: 'New persona' })).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Back' }));
    expect(within(page()).getByRole('heading', { level: 1, name: 'Personas' })).toBeTruthy();
    expect(address()).toBe('/?settings=personas');
    fireEvent.click(screen.getByRole('button', { name: 'New persona' }));
    fireEvent.keyDown(document.activeElement ?? document.body, { key: 'Escape' });
    await waitFor(() =>
      expect(within(page()).getByRole('heading', { level: 1, name: 'Personas' })).toBeTruthy(),
    );
    expect(address()).toBe('/?settings=personas');
  });

  it('the top bar is the drawn one: an icon-only Back, the name beside it, no dotted rule', () => {
    renderAt('/?settings=memory');
    const back = screen.getByRole('button', { name: 'Back' });
    expect(back.textContent).toBe('');
    expect(within(page()).getByRole('heading', { level: 1, name: 'Memory' })).toBeTruthy();
    expect(page().querySelector('.set-rule')).toBeNull();
  });

  it('a person who is not the administrator does not see Models, Providers or Agents', () => {
    signInAs(USER);
    renderAt('/?settings=list');
    expect(
      within(rows())
        .getAllByRole('button')
        .map((b) => b.textContent),
    ).toEqual(['Chat', 'Personas', 'Skills', 'Memory', 'Signed-in devices', 'System']);
  });

  it('a row opens its part as a screen of its own, named in the top bar, with Back to the list', async () => {
    renderAt('/chat/c1?settings=list');
    fireEvent.click(within(rows()).getByRole('button', { name: 'Memory' }));
    await waitFor(() => expect(address()).toBe('/chat/c1?settings=memory'));
    expect(how()).toBe('PUSH');
    expect(within(page()).getByRole('heading', { level: 1, name: 'Memory' })).toBeTruthy();
    expect(within(page()).getAllByRole('heading', { level: 2 })).toHaveLength(1); // only this part
    expect(screen.queryByRole('list', { name: 'Settings sections' })).toBeNull();
    // Back goes over the step that opened the part, to the list; Back again closes Settings.
    fireEvent.click(screen.getByRole('button', { name: 'Back' }));
    await waitFor(() => expect(address()).toBe('/chat/c1?settings=list'));
    expect(how()).toBe('POP');
    fireEvent.click(screen.getByRole('button', { name: 'Back' }));
    await waitFor(() => expect(address()).toBe('/chat/c1'));
  });

  it('an address that names a part opens that part alone; Back replaces it with the list', async () => {
    renderAt('/?settings=chat');
    expect(within(page()).getByRole('heading', { level: 1, name: 'Chat' })).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Back' }));
    await waitFor(() => expect(address()).toBe('/?settings=list'));
    expect(how()).toBe('REPLACE');
  });

  it('Escape goes from a part to the list, and from the list leaves Settings', async () => {
    renderAt('/?settings=chat');
    fireEvent.keyDown(document, { key: 'Escape' });
    await waitFor(() => expect(address()).toBe('/?settings=list'));
    fireEvent.keyDown(document, { key: 'Escape' });
    await waitFor(() => expect(screen.queryByRole('region', { name: 'Settings' })).toBeNull());
    expect(address()).toBe('/');
  });

  it('a part opened from the list, then the window widened: Back leaves Settings, not the list', async () => {
    renderAt('/chat/c1');
    fireEvent.click(screen.getByRole('button', { name: 'open list' }));
    await waitFor(() => expect(address()).toBe('/chat/c1?settings=list'));
    fireEvent.click(within(rows()).getByRole('button', { name: 'Memory' }));
    await waitFor(() => expect(address()).toBe('/chat/c1?settings=memory'));
    act(() => setPhone(false));
    fireEvent.click(screen.getByRole('button', { name: 'Back' }));
    await waitFor(() => expect(address()).toBe('/chat/c1'));
  });

  describe('a provider on a phone', () => {
    const provider = makeProvider({ models: [makeModel()] });
    beforeEach(() => {
      vi.mocked(providersApi.list).mockResolvedValue([provider]);
    });

    it('is a screen of its own: its name and Edit provider in the top bar, Back one level at a time', async () => {
      renderAt('/?settings=list');
      fireEvent.click(within(rows()).getByRole('button', { name: 'Providers' }));
      fireEvent.click(await screen.findByRole('button', { name: /openai/ }));
      await waitFor(() => expect(address()).toBe('/?settings=providers&provider=p1'));
      expect(how()).toBe('PUSH');
      expect(within(page()).getByRole('heading', { level: 1, name: 'openai' })).toBeTruthy();
      fireEvent.click(within(page()).getByRole('button', { name: 'Edit provider' }));
      await waitFor(() => expect(address()).toBe('/?settings=providers&provider=p1&form=edit'));
      expect(within(page()).getByRole('heading', { level: 1, name: 'Edit openai' })).toBeTruthy();
      expect(within(page()).queryByRole('button', { name: 'Edit provider' })).toBeNull();
      // Back: the form, the provider, the Providers list, the list of parts.
      fireEvent.click(screen.getByRole('button', { name: 'Back' }));
      await waitFor(() => expect(address()).toBe('/?settings=providers&provider=p1'));
      fireEvent.click(screen.getByRole('button', { name: 'Back' }));
      await waitFor(() => expect(address()).toBe('/?settings=providers'));
      expect(within(page()).getByRole('heading', { level: 1, name: 'Providers' })).toBeTruthy();
      fireEvent.click(screen.getByRole('button', { name: 'Back' }));
      await waitFor(() => expect(address()).toBe('/?settings=list'));
    });

    it('the top-bar Edit provider is off while the provider is busy and on again after', async () => {
      renderAt('/?settings=providers&provider=p1');
      const edit = () => within(page()).getByRole('button', { name: 'Edit provider' });
      await within(page()).findByRole('heading', { level: 1, name: 'openai' });
      expect(edit()).toBeEnabled();
      let finish: (value: never) => void = () => undefined;
      vi.spyOn(providersApi, 'update').mockReturnValue(
        new Promise((resolve) => (finish = resolve)),
      );
      fireEvent.click(within(page()).getByRole('switch', { name: 'Enabled' }));
      await waitFor(() => expect(edit()).toBeDisabled());
      finish(provider as never);
      await waitFor(() => expect(edit()).toBeEnabled());
    });

    it('reached by its address, Back and Escape go up one level, then to the list of parts', async () => {
      renderAt('/?settings=providers&provider=p1');
      expect(await within(page()).findByRole('heading', { level: 1, name: 'openai' })).toBeTruthy();
      fireEvent.keyDown(document, { key: 'Escape' });
      await waitFor(() => expect(address()).toBe('/?settings=providers'));
      fireEvent.click(screen.getByRole('button', { name: 'Back' }));
      await waitFor(() => expect(address()).toBe('/?settings=list'));
    });

    it('a changed form asks before Back, and Discard goes up one level with no second question', async () => {
      renderAt('/?settings=providers&form=new');
      fireEvent.change(await screen.findByLabelText(/^Name/), { target: { value: 'work' } });
      fireEvent.click(screen.getByRole('button', { name: 'Back' }));
      const dialog = await screen.findByRole('dialog', { name: 'Discard your changes?' });
      fireEvent.click(within(dialog).getByRole('button', { name: 'Discard changes' }));
      await waitFor(() => expect(address()).toBe('/?settings=providers'));
      expect(screen.queryByRole('dialog', { name: 'Discard your changes?' })).toBeNull();
    });
  });

  it('a part the person may not see falls back to Chat', () => {
    signInAs(USER);
    renderAt('/?settings=models');
    expect(within(page()).getByRole('heading', { level: 1, name: 'Chat' })).toBeTruthy();
  });

  it('the light in the top bar reads Saved after a change, and Not saved beside a failed one', async () => {
    renderAt('/?settings=chat');
    act(() => markSaved());
    expect(await within(page()).findByRole('status')).toHaveTextContent('Saved');
    act(() => {
      resetSaveLight();
      useSaveLight.getState().set({ state: 'error' });
    });
    expect(await within(page()).findByRole('status')).toHaveTextContent('Not saved');
  });
});
