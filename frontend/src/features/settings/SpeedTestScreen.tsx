import { useEffect, useRef } from 'react';
import type { ModelLike } from '../../lib/model-options';
import { SpeedTestPanel } from './SpeedTestPanel';
import { useLeaveGuard } from './useLeaveGuard';
import { useSubScreen } from './useSubScreen';

/**
 * The speed test in Models, opened by the Speed test button beside the search. On a computer it opens in
 * the column under the search. On a phone it is a screen of its own (its name in the top bar, Back to
 * Models). It stays mounted while closed, so closing the screen does not lose a running test (leaving
 * Models does). Back lands on `returnTo`, the button that opened it.
 */
export function SpeedTestScreen({
  id,
  models,
  open,
  onClose,
  returnTo,
}: {
  id: string;
  models: ModelLike[];
  open: boolean;
  onClose: () => void;
  returnTo: React.RefObject<HTMLElement | null>;
}) {
  const phone = useLeaveGuard().phone;
  const screen = useRef<HTMLDivElement>(null);
  const opened = useRef(false);
  useSubScreen(phone && open, 'Speed test', onClose);
  useEffect(() => {
    // On a phone the button that was pressed is hidden by now: focus moves to the screen, and back on Back.
    if (open && phone) screen.current?.focus();
    else if (!open && opened.current && phone) returnTo.current?.querySelector('button')?.focus();
    opened.current = open;
  }, [open, phone, returnTo]);

  return (
    <div id={id} ref={screen} data-subscreen="" tabIndex={-1} hidden={!open}>
      <SpeedTestPanel models={models} />
    </div>
  );
}
