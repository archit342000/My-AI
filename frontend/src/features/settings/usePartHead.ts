import { useContext, useEffect, useRef } from 'react';
import { PartHeadContext, type PartHeadAction } from './PartHeadContext';

/**
 * Puts a name, and optionally one icon action, in the phone's top bar while the part shows a screen of its
 * own. The action's handler is read when pressed, so a new
 * function each render does not start an update.
 */
export function usePartHead(title: string, action?: PartHeadAction): void {
  const { setHead } = useContext(PartHeadContext);
  const handler = useRef(action?.onPress);
  handler.current = action?.onPress;
  const icon = action?.icon;
  const label = action?.label;
  const disabled = action?.disabled;
  useEffect(() => {
    setHead({
      title,
      action:
        icon && label ? { icon, label, disabled, onPress: () => handler.current?.() } : undefined,
    });
    return () => setHead(null);
  }, [setHead, title, icon, label, disabled]);
}
