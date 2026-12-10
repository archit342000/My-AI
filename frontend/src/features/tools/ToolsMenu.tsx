import {
  Button,
  PHONE_QUERY,
  Popover,
  Sheet,
  TickRule,
  Toggle,
  useMediaQuery,
} from '@archit342000/console-react';
import { useRef, useState } from 'react';
import { Icon } from '../../components/icons/Icon';
import { useSettingsStore } from '../../state/settings-store';
import { availableModes } from './modes';
import { useModalStore } from '../../state/modal-store';
import { useIsAdmin } from '../../state/user-store';

/**
 * Wrench button next to the composer: mode toggles plus browser and code-run dialogs. On a computer
 * the panel is a solid Popover above the box; on a phone it is the library's Sheet, rising from the
 * bottom over a veil (rule book Part 6). Both close on Escape and Back; the focus goes back to the
 * wrench.
 */
export function ToolsMenu() {
  const [open, setOpen] = useState(false);
  const phone = useMediaQuery(PHONE_QUERY);
  const anchorRef = useRef<HTMLButtonElement>(null);
  const modes = useSettingsStore((s) => s.modes);
  const setMode = useSettingsStore((s) => s.setMode);
  const show = useModalStore((s) => s.show);
  const isAdmin = useIsAdmin();
  // Git and the browser portal reach host-wide tools: admin only.
  const modeList = availableModes(isAdmin);
  // The popover says why it closed (an outside press leaves the focus where the person put it);
  // the sheet closes by its veil, Back or Escape alike, and the focus goes back to the wrench.
  const close = (reason?: string) => {
    setOpen(false);
    if (reason === 'escape') anchorRef.current?.focus();
  };

  const panel = (
    <div className="tools-panel">
      {modeList.map((mode) => (
        <Toggle
          key={mode.key}
          checked={modes[mode.key]}
          onChange={(value) => setMode(mode.key, value)}
          label={mode.name}
          description={mode.description}
        />
      ))}
      <TickRule className="tools-panel__divider" />
      {isAdmin ? (
        <Button
          variant="ghost"
          onClick={() => {
            setOpen(false);
            show('portal');
          }}
        >
          Open browser portal
        </Button>
      ) : null}
      <Button
        variant="ghost"
        onClick={() => {
          setOpen(false);
          show('code-history');
        }}
      >
        Code execution history
      </Button>
    </div>
  );

  return (
    <div id="tools-container">
      <button
        ref={anchorRef}
        id="tools-button"
        type="button"
        className="ui-icon-button"
        title="Tools"
        aria-label="AI tools"
        aria-haspopup="dialog"
        aria-expanded={open}
        onClick={() => setOpen((value) => !value)}
      >
        <Icon name="tool" size={19} />
      </button>
      {phone ? (
        <Sheet open={open} onClose={() => close('escape')} label="AI tools" role="dialog">
          {panel}
        </Sheet>
      ) : (
        <Popover
          open={open}
          anchorRef={anchorRef}
          placement="top"
          onClose={close}
          role="dialog"
          label="AI tools"
          width={320}
        >
          {panel}
        </Popover>
      )}
    </div>
  );
}
