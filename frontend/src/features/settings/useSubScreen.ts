import { useContext, useEffect, useRef } from 'react';
import { SubScreenContext } from './SubScreenContext';

/**
 * While `active`, the settings frame's top bar shows `title`, and its Back and Escape call `onBack` instead
 * of leaving the part. `active` is true only on a phone: a computer keeps the form or panel in place.
 * `onBack` is read through a ref, so a new function on every render does not register again.
 */
export function useSubScreen(active: boolean, title: string, onBack: () => void) {
  const { register } = useContext(SubScreenContext);
  const back = useRef(onBack);
  back.current = onBack;
  useEffect(() => {
    if (!active) return undefined;
    register({ title, onBack: () => back.current() });
    return () => register(null);
  }, [active, title, register]);
}
