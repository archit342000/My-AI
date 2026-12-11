import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import { useLongPress } from './useLongPress';

function Row({ onOpen }: { onOpen: (x: number, y: number) => void }) {
  const press = useLongPress(onOpen);
  return (
    <div data-testid="row" {...press}>
      row
    </div>
  );
}

const touch = (x: number, y: number) => ({ touches: [{ clientX: x, clientY: y }] });

describe('useLongPress', () => {
  beforeEach(() => vi.useFakeTimers());
  afterEach(() => vi.useRealTimers());

  it('opens after 500 ms of holding, at the finger', () => {
    const open = vi.fn();
    render(<Row onOpen={open} />);
    fireEvent.touchStart(screen.getByTestId('row'), touch(10, 20));
    vi.advanceTimersByTime(499);
    expect(open).not.toHaveBeenCalled();
    vi.advanceTimersByTime(1);
    expect(open).toHaveBeenCalledWith(10, 20);
  });

  it('does not open when the finger lifts before 500 ms', () => {
    const open = vi.fn();
    render(<Row onOpen={open} />);
    const row = screen.getByTestId('row');
    fireEvent.touchStart(row, touch(10, 20));
    vi.advanceTimersByTime(200);
    fireEvent.touchEnd(row);
    vi.advanceTimersByTime(1000);
    expect(open).not.toHaveBeenCalled();
  });

  it('does not open when the finger moves away', () => {
    const open = vi.fn();
    render(<Row onOpen={open} />);
    const row = screen.getByTestId('row');
    fireEvent.touchStart(row, touch(10, 20));
    fireEvent.touchMove(row, touch(60, 20));
    vi.advanceTimersByTime(1000);
    expect(open).not.toHaveBeenCalled();
  });

  it('does not open when the browser takes the touch over', () => {
    const open = vi.fn();
    render(<Row onOpen={open} />);
    const row = screen.getByTestId('row');
    fireEvent.touchStart(row, touch(10, 20));
    fireEvent.touchCancel(row);
    vi.advanceTimersByTime(1000);
    expect(open).not.toHaveBeenCalled();
  });

  it('a second touch on the row does not leave the first timer running', () => {
    const open = vi.fn();
    render(<Row onOpen={open} />);
    const row = screen.getByTestId('row');
    fireEvent.touchStart(row, touch(1, 1));
    vi.advanceTimersByTime(300);
    fireEvent.touchStart(row, touch(2, 2));
    vi.advanceTimersByTime(300); // the first timer would fire here
    expect(open).not.toHaveBeenCalled();
    vi.advanceTimersByTime(200);
    expect(open).toHaveBeenCalledTimes(1);
    expect(open).toHaveBeenCalledWith(2, 2);
  });

  it('a row that goes away while pressed never opens a menu (the phone drawer unmounts its rows)', () => {
    const open = vi.fn();
    const { unmount } = render(<Row onOpen={open} />);
    fireEvent.touchStart(screen.getByTestId('row'), touch(10, 20));
    unmount();
    vi.advanceTimersByTime(1000);
    expect(open).not.toHaveBeenCalled();
  });
});
