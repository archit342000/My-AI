import { createContext } from 'react';

/**
 * What the settings page and its forms share about leaving with something changed: whether a form
 * has changes, the moves that must ask first, and the viewport the layout follows.
 */
export interface LeaveGuard {
  /** True while a form holds changes that are not saved. */
  dirty: boolean;
  /** A form (named by `source`) reports whether it holds changes, and clears it when it closes. */
  setDirty: (source: string, dirty: boolean) => void;
  /** A move that is not navigation (Cancel, New, another row): asks first when a form is changed. */
  ask: (proceed: () => void) => void;
  /** A move that navigates: asks first on a phone; on a computer the router's blocker asks. */
  leave: (proceed: () => void) => void;
  /**
   * A form's own move after it was saved or its changes were discarded: the form (named by `source`) is
   * cleared at once, so the router's blocker lets the move through, and on a phone the sticky back layer
   * is released and its history step settles before `move` runs. One move at a time (`moving`).
   */
  proceed: (source: string, move: () => void) => void;
  /** True while a `proceed` move is pending: forms switch their controls off and other moves are ignored. */
  moving: boolean;
  /** Whether the layout is a phone's. It keeps its value while a form is changed. */
  phone: boolean;
}

/** Without a provider (a list on its own) nothing is ever changed, so every move goes ahead. */
const NO_GUARD: LeaveGuard = {
  dirty: false,
  setDirty: () => undefined,
  ask: (proceed) => proceed(),
  leave: (proceed) => proceed(),
  proceed: (_source, move) => move(),
  moving: false,
  phone: false,
};

export const LeaveGuardContext = createContext<LeaveGuard>(NO_GUARD);
