import { afterEach, describe, expect, it, vi } from 'vitest';
import { act, fireEvent, screen } from '@testing-library/react';
import { renderWithDataRouter } from '../../test/render';
import { resetViewport, setPhone } from '../../test/viewport';
import { LeaveGuardProvider } from './LeaveGuardProvider';
import { SpeedTestEntry } from './SpeedTestEntry';
import { SubScreenContext, type SubScreen } from './SubScreenContext';

vi.mock('./SpeedTestPanel', () => ({ SpeedTestPanel: () => <div>the speed test panel</div> }));

function mount(phone: boolean) {
  setPhone(phone);
  const registered: Array<SubScreen | null> = [];
  renderWithDataRouter(
    <LeaveGuardProvider>
      <SubScreenContext.Provider value={{ register: (s) => registered.push(s) }}>
        <SpeedTestEntry models={[]} />
      </SubScreenContext.Provider>
    </LeaveGuardProvider>,
  );
  return registered;
}

describe('SpeedTestEntry', () => {
  afterEach(() => resetViewport());

  it('on a computer the panel sits in the column under its heading', () => {
    const registered = mount(false);
    expect(screen.getByText('the speed test panel')).toBeVisible();
    expect(screen.getByRole('heading', { name: 'Speed test' })).toBeTruthy();
    expect(registered).toHaveLength(0);
  });

  it('on a phone a row opens the test as a screen of its own, and Back returns to the row', () => {
    const registered = mount(true);
    // Mounted, so a running test is kept, but out of sight until opened.
    expect(screen.getByText('the speed test panel', { selector: 'div' })).not.toBeVisible();
    fireEvent.click(screen.getByRole('button', { name: /Speed test/ }));
    expect(registered[registered.length - 1]?.title).toBe('Speed test');
    expect(screen.getByText('the speed test panel')).toBeVisible();
    // The row that was pressed is hidden: focus moves to the screen.
    expect(document.activeElement).toBe(screen.getByText('the speed test panel').parentElement);
    act(() => registered[registered.length - 1]?.onBack());
    expect(registered[registered.length - 1]).toBeNull();
    expect(screen.getByText('the speed test panel')).not.toBeVisible();
    expect(document.activeElement).toBe(screen.getByRole('button', { name: /Speed test/ }));
  });
});
