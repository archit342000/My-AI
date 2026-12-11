import { LeaveGuardProvider } from './LeaveGuardProvider';
import { PartHead } from './PartHead';
import { SettingsFrame } from './SettingsFrame';

/**
 * Settings: a full page over the content panel, with Back. On a computer a list of its parts beside one
 * scrolling column that holds every part; on a phone a list of the parts first, and each part its own
 * screen. Settings are kept the moment they change; the light in the header says so. Only a new or edited
 * list item has a Save button, and leaving it with changes asks first (`LeaveGuardProvider`).
 */
export function SettingsPage() {
  return (
    <LeaveGuardProvider>
      <PartHead>
        <SettingsFrame />
      </PartHead>
    </LeaveGuardProvider>
  );
}
