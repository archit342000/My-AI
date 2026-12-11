import { useContext } from 'react';
import { LeaveGuardContext, type LeaveGuard } from './LeaveGuardContext';

/** The leave guard of the settings page (a no-op outside it). */
export function useLeaveGuard(): LeaveGuard {
  return useContext(LeaveGuardContext);
}
