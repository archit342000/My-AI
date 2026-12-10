import { useContext, type ReactNode } from 'react';
import { createPortal } from 'react-dom';
import { PageActionsSlot } from './page-header-context';

/** Buttons of the current page, shown at the end of the app header (after Files). Rendered in place when there is no app header. */
export function PageActions({ children }: { children: ReactNode }) {
  const slot = useContext(PageActionsSlot);
  if (slot === undefined) return <>{children}</>;
  return slot ? createPortal(children, slot) : null;
}
