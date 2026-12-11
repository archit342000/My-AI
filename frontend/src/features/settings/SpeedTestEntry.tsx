import { useEffect, useRef, useState } from 'react';
import { Row } from '@archit342000/console-react';
import { Icon } from '../../components/icons/Icon';
import type { ModelLike } from '../../lib/model-options';
import { SpeedTestPanel } from './SpeedTestPanel';
import { SubHead } from './forms';
import { useLeaveGuard } from './useLeaveGuard';
import { useSubScreen } from './useSubScreen';

/**
 * Where the speed test sits in Models. On a computer it is part of the column. On a phone it is a row
 * that opens the test as a screen of its own, with Back to Models; the test stays mounted while Models
 * is open, so closing the screen does not lose a running one (leaving Models does).
 */
export function SpeedTestEntry({ models }: { models: ModelLike[] }) {
  const phone = useLeaveGuard().phone;
  const [open, setOpen] = useState(false);
  const row = useRef<HTMLDivElement>(null);
  const screen = useRef<HTMLDivElement>(null);
  const opened = useRef(false);
  useSubScreen(phone && open, 'Speed test', () => setOpen(false));
  // Back from the screen lands on the row that opened it.
  useEffect(() => {
    // The row that was pressed is hidden by now: focus moves to the screen, and back to the row on Back.
    if (open) screen.current?.focus();
    else if (opened.current) row.current?.querySelector<HTMLElement>('button')?.focus();
    opened.current = open;
  }, [open]);

  if (!phone) {
    return (
      <>
        <SubHead>Speed test</SubHead>
        <SpeedTestPanel models={models} />
      </>
    );
  }
  return (
    <>
      <div ref={row} hidden={open}>
        <SubHead>Speed test</SubHead>
        <Row
          title="Speed test"
          sub="Times a model as its memory fills."
          end={<Icon name="chevron-right" size={16} />}
          onPress={() => setOpen(true)}
        />
      </div>
      <div ref={screen} data-subscreen="" tabIndex={-1} hidden={!open}>
        <SpeedTestPanel models={models} />
      </div>
    </>
  );
}
