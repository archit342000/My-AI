import { useEffect, useRef, type TouchEvent } from 'react';

/** 500 ms touch long-press opens the context menu (legacy touchstart/touchend logic). */
export function useLongPress(open: (x: number, y: number) => void) {
  const timer = useRef<number | undefined>(undefined);
  const fired = useRef(false);
  const start = useRef({ x: 0, y: 0 });
  // The phone's drawer unmounts its rows when it closes: a press still waiting must not fire for a
  // gone row.
  useEffect(() => () => window.clearTimeout(timer.current), []);
  return {
    onTouchStart: (e: TouchEvent<HTMLElement>) => {
      const t = e.touches[0];
      if (!t) return;
      fired.current = false;
      start.current = { x: t.clientX, y: t.clientY };
      window.clearTimeout(timer.current);
      timer.current = window.setTimeout(() => {
        fired.current = true;
        navigator.vibrate?.(50);
        open(start.current.x, start.current.y);
      }, 500);
    },
    onTouchMove: (e: TouchEvent<HTMLElement>) => {
      const t = e.touches[0];
      if (!t) return;
      if (Math.abs(t.clientX - start.current.x) > 10 || Math.abs(t.clientY - start.current.y) > 10)
        window.clearTimeout(timer.current);
    },
    // The browser took the touch over (a system gesture): no finger is down, so no menu.
    onTouchCancel: () => window.clearTimeout(timer.current),
    onTouchEnd: (e: TouchEvent<HTMLElement>) => {
      window.clearTimeout(timer.current);
      if (fired.current && e.cancelable) e.preventDefault();
    },
  };
}
