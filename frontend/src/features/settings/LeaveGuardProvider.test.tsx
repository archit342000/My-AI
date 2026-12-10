import { afterEach, describe, expect, it, vi } from 'vitest';
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { useEffect } from 'react';
import { useLocation, useNavigate } from 'react-router';
import { resetBackLayers } from '@archit342000/console-react';
import { renderWithDataRouter } from '../../test/render';
import { resetViewport, setPhone } from '../../test/viewport';
import { LeaveGuardProvider } from './LeaveGuardProvider';
import { useLeaveGuard } from './useLeaveGuard';

/** A stand-in for a list with a form: a switch that makes it hold changes, and the moves that must ask. */
function Fake({ moved }: { moved: () => void }) {
  const guard = useLeaveGuard();
  const navigate = useNavigate();
  const location = useLocation();
  const { setDirty } = guard;
  useEffect(() => () => setDirty('form', false), [setDirty]);
  return (
    <div>
      <output data-testid="at">{location.pathname}</output>
      <output data-testid="layout">{guard.phone ? 'phone' : 'computer'}</output>
      <button onClick={() => guard.setDirty('form', true)}>change</button>
      <button onClick={() => guard.setDirty('form', false)}>clear</button>
      <button onClick={() => guard.ask(moved)}>ask</button>
      <button onClick={() => guard.leave(() => navigate('/elsewhere'))}>leave</button>
      <button onClick={() => navigate('/elsewhere')}>go</button>
      <button
        onClick={() => guard.proceed('form', () => navigate('/elsewhere', { replace: true }))}
      >
        proceed
      </button>
      <button
        onClick={() => {
          guard.proceed('form', moved);
          guard.proceed('form', moved);
        }}
      >
        proceed twice
      </button>
      <output data-testid="moving">{guard.moving ? 'moving' : 'idle'}</output>
      <output data-testid="dirty">{guard.dirty ? 'dirty' : 'clean'}</output>
    </div>
  );
}
function setup() {
  const moved = vi.fn();
  renderWithDataRouter(
    <LeaveGuardProvider>
      <Fake moved={moved} />
    </LeaveGuardProvider>,
    { route: '/here' },
  );
  return moved;
}
const click = (name: string) => fireEvent.click(screen.getByRole('button', { name }));
const question = () => screen.queryByRole('dialog', { name: 'Discard your changes?' });
const at = () => screen.getByTestId('at').textContent;

describe('LeaveGuardProvider', () => {
  afterEach(() => {
    resetViewport();
    resetBackLayers();
  });

  it('with nothing changed every move goes ahead at once', () => {
    const moved = setup();
    click('ask');
    expect(moved).toHaveBeenCalledTimes(1);
    expect(question()).toBeNull();
    click('go');
    return waitFor(() => expect(at()).toBe('/elsewhere'));
  });

  it('a move that is not navigation asks first; Cancel keeps, a later move still asks, Discard changes goes', async () => {
    const moved = setup();
    click('change');
    click('ask');
    const dialog = await screen.findByRole('dialog', { name: 'Discard your changes?' });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Cancel' }));
    await waitFor(() => expect(question()).toBeNull());
    expect(moved).not.toHaveBeenCalled();
    click('ask');
    fireEvent.click(
      within(await screen.findByRole('dialog', { name: 'Discard your changes?' })).getByRole(
        'button',
        { name: 'Discard changes' },
      ),
    );
    expect(moved).toHaveBeenCalledTimes(1);
  });

  it('a form that closes (clears itself) makes nothing ask', () => {
    const moved = setup();
    click('change');
    click('clear');
    click('ask');
    expect(moved).toHaveBeenCalledTimes(1);
    expect(question()).toBeNull();
  });

  describe('proceed (a form closing after Save or Discard)', () => {
    it('on a computer moves without a second question, and leaves nothing changed', async () => {
      setup();
      click('change');
      click('proceed');
      await waitFor(() => expect(at()).toBe('/elsewhere'));
      expect(question()).toBeNull();
      expect(screen.getByTestId('dirty')).toHaveTextContent('clean');
    });

    it('on a phone lets go of the back layer, then moves, with no question', async () => {
      setPhone(true);
      setup();
      click('change');
      await waitFor(() => expect(window.history.state).toMatchObject({ backLayer: true }));
      click('proceed');
      await waitFor(() => expect(at()).toBe('/elsewhere'));
      expect(question()).toBeNull();
      expect(window.history.state).not.toMatchObject({ backLayer: true });
      await waitFor(() => expect(screen.getByTestId('moving')).toHaveTextContent('idle'));
    });

    it('moves once, however many times it is called, and ignores other moves meanwhile', async () => {
      const moved = setup();
      click('change');
      click('proceed twice');
      expect(moved).toHaveBeenCalledTimes(1);
      await waitFor(() => expect(screen.getByTestId('moving')).toHaveTextContent('idle'));
    });
  });

  describe('on a computer', () => {
    it("the router's blocker asks before any navigation while a form is changed", async () => {
      setup();
      click('change');
      click('go');
      const dialog = await screen.findByRole('dialog', { name: 'Discard your changes?' });
      expect(at()).toBe('/here');
      fireEvent.click(within(dialog).getByRole('button', { name: 'Cancel' }));
      await waitFor(() => expect(question()).toBeNull());
      expect(at()).toBe('/here');
      click('go');
      fireEvent.click(
        within(await screen.findByRole('dialog', { name: 'Discard your changes?' })).getByRole(
          'button',
          { name: 'Discard changes' },
        ),
      );
      await waitFor(() => expect(at()).toBe('/elsewhere'));
    });

    it('a question already open is answered by its own move, not by a Back pressed meanwhile', async () => {
      const moved = setup();
      click('change');
      click('ask');
      await screen.findByRole('dialog', { name: 'Discard your changes?' });
      click('go'); // a navigation the blocker holds back while the first question is open
      fireEvent.click(
        within(await screen.findByRole('dialog', { name: 'Discard your changes?' })).getByRole(
          'button',
          { name: 'Discard changes' },
        ),
      );
      expect(moved).toHaveBeenCalledTimes(1);
      await waitFor(() => expect(question()).toBeNull());
      expect(at()).toBe('/here');
    });

    it('leave lets the move through, because the blocker is what asks', async () => {
      setup();
      click('change');
      click('leave');
      expect(await screen.findByRole('dialog', { name: 'Discard your changes?' })).toBeTruthy();
      expect(at()).toBe('/here');
    });
  });

  describe('on a phone', () => {
    it('leave asks first, and Discard changes lets go of the back layer and then moves', async () => {
      setPhone(true);
      setup();
      click('change');
      click('leave');
      const dialog = await screen.findByRole('dialog', { name: 'Discard your changes?' });
      expect(at()).toBe('/here');
      fireEvent.click(within(dialog).getByRole('button', { name: 'Discard changes' }));
      await waitFor(() => expect(at()).toBe('/elsewhere'));
      // The layer let go of its step: no back layer is left in the history.
      expect(window.history.state).not.toMatchObject({ backLayer: true });
    });

    it("the system's Back asks, and keeping the form leaves the layer armed for the next Back", async () => {
      setPhone(true);
      setup();
      click('change');
      // The layer puts its step in the history a moment after the form changes.
      await waitFor(() => expect(window.history.state).toMatchObject({ backLayer: true }));
      act(() => window.history.back());
      const dialog = await screen.findByRole('dialog', { name: 'Discard your changes?' });
      fireEvent.click(within(dialog).getByRole('button', { name: 'Cancel' }));
      await waitFor(() => expect(question()).toBeNull());
      expect(at()).toBe('/here');
      // Keeping the form put the layer's step back, so the next Back asks again.
      await waitFor(() => expect(window.history.state).toMatchObject({ backLayer: true }));
      act(() => window.history.back());
      expect(await screen.findByRole('dialog', { name: 'Discard your changes?' })).toBeTruthy();
    });
  });

  it('nothing switches while a form is changed: the layout keeps its viewport until the form closes', async () => {
    setPhone(true);
    setup();
    expect(screen.getByTestId('layout')).toHaveTextContent('phone');
    click('change');
    act(() => setPhone(false));
    expect(screen.getByTestId('layout')).toHaveTextContent('phone');
    click('clear');
    await waitFor(() => expect(screen.getByTestId('layout')).toHaveTextContent('computer'));
  });

  it('asks the browser before a reload while a form is changed', () => {
    setup();
    const event = () => {
      const e = new Event('beforeunload', { cancelable: true });
      window.dispatchEvent(e);
      return e.defaultPrevented;
    };
    expect(event()).toBe(false);
    click('change');
    expect(event()).toBe(true);
  });
});

describe('useLeaveGuard without a provider', () => {
  it('is a no-op: nothing is ever changed and every move goes ahead', () => {
    const moved = vi.fn();
    function Alone() {
      const guard = useLeaveGuard();
      return (
        <button
          onClick={() => {
            guard.setDirty('x', true);
            guard.ask(moved);
          }}
        >
          go
        </button>
      );
    }
    render(<Alone />);
    fireEvent.click(screen.getByRole('button', { name: 'go' }));
    expect(moved).toHaveBeenCalledTimes(1);
  });
});
