import { useRef, useState } from 'react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { act, fireEvent, screen } from '@testing-library/react';
import { renderWithDataRouter } from '../../test/render';
import { resetViewport, setPhone } from '../../test/viewport';
import { LeaveGuardProvider } from './LeaveGuardProvider';
import { SpeedTestScreen } from './SpeedTestScreen';
import { SubScreenContext, type SubScreen } from './SubScreenContext';

vi.mock('./SpeedTestPanel', () => ({ SpeedTestPanel: () => <div>the speed test panel</div> }));

function Host() {
  const [open, setOpen] = useState(false);
  const bar = useRef<HTMLDivElement>(null);
  return (
    <>
      <div ref={bar}>
        <button type="button" onClick={() => setOpen(true)}>
          Speed test
        </button>
      </div>
      <SpeedTestScreen
        id="st"
        models={[]}
        open={open}
        onClose={() => setOpen(false)}
        returnTo={bar}
      />
    </>
  );
}

function mount(phone: boolean) {
  setPhone(phone);
  const registered: Array<SubScreen | null> = [];
  renderWithDataRouter(
    <LeaveGuardProvider>
      <SubScreenContext.Provider value={{ register: (s) => registered.push(s) }}>
        <Host />
      </SubScreenContext.Provider>
    </LeaveGuardProvider>,
  );
  return registered;
}

describe('SpeedTestScreen', () => {
  afterEach(() => resetViewport());

  it('on a computer the panel opens in the column and registers no screen', () => {
    const registered = mount(false);
    expect(screen.getByText('the speed test panel')).not.toBeVisible();
    fireEvent.click(screen.getByRole('button', { name: 'Speed test' }));
    expect(screen.getByText('the speed test panel')).toBeVisible();
    expect(registered).toHaveLength(0);
  });

  it('on a phone the button opens the test as a screen of its own, and Back returns to the button', () => {
    const registered = mount(true);
    // Mounted, so a running test is kept, but out of sight until opened.
    expect(screen.getByText('the speed test panel')).not.toBeVisible();
    fireEvent.click(screen.getByRole('button', { name: 'Speed test' }));
    expect(registered[registered.length - 1]?.title).toBe('Speed test');
    expect(screen.getByText('the speed test panel')).toBeVisible();
    expect(document.activeElement).toBe(screen.getByText('the speed test panel').parentElement);
    act(() => registered[registered.length - 1]?.onBack());
    expect(registered[registered.length - 1]).toBeNull();
    expect(screen.getByText('the speed test panel')).not.toBeVisible();
    expect(document.activeElement).toBe(screen.getByRole('button', { name: 'Speed test' }));
  });
});
