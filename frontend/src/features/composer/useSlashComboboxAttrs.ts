import { useEffect, type RefObject } from 'react';

/**
 * The message box's text area takes no attributes of its own, so the slash list's combobox wiring
 * is put on it here. It runs after every render because the box can mount late (a chat that failed
 * to load renders nothing); setting the same attributes again is harmless.
 */
export function useSlashComboboxAttrs(
  input: RefObject<HTMLTextAreaElement | null>,
  open: boolean,
  listId: string,
  activeIndex: number,
) {
  useEffect(() => {
    const el = input.current;
    if (!el) return;
    el.setAttribute('role', 'combobox');
    el.setAttribute('aria-autocomplete', 'list');
    el.setAttribute('aria-expanded', String(open));
    if (open) {
      el.setAttribute('aria-controls', listId);
      el.setAttribute('aria-activedescendant', `${listId}-${activeIndex}`);
    } else {
      el.removeAttribute('aria-controls');
      el.removeAttribute('aria-activedescendant');
    }
  });
}
