import { PHONE_QUERY } from '@archit342000/console-react';

const original = {
  matchMedia: window.matchMedia,
  innerWidth: window.innerWidth,
};
let current = false;
const listeners = new Set<(event: MediaQueryListEvent) => void>();

/**
 * Makes the window a phone's (or a computer's) for a test, and tells whoever is listening for the change.
 * The package reads the media query for layout and the window's width for its back layers, so both are
 * set. Call `resetViewport` after the test.
 */
export function setPhone(phone: boolean): void {
  current = phone;
  window.innerWidth = phone ? 390 : 1280;
  window.matchMedia = ((query: string) => ({
    // Read when asked, so a list that was handed out earlier follows the change.
    get matches() {
      return query === PHONE_QUERY ? current : false;
    },
    media: query,
    onchange: null,
    addListener: () => undefined,
    removeListener: () => undefined,
    addEventListener: (_type: string, fn: (event: MediaQueryListEvent) => void) =>
      listeners.add(fn),
    removeEventListener: (_type: string, fn: (event: MediaQueryListEvent) => void) =>
      listeners.delete(fn),
    dispatchEvent: () => false,
  })) as unknown as typeof window.matchMedia;
  for (const fn of listeners) fn({ matches: phone } as MediaQueryListEvent);
}

export function resetViewport(): void {
  listeners.clear();
  window.innerWidth = original.innerWidth;
  window.matchMedia = original.matchMedia;
}
