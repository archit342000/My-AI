import '@testing-library/jest-dom/vitest';
import { beforeEach } from 'vitest';
import { initUserStorage } from '../lib/user-storage';
import { useAttachmentStore } from '../state/attachment-store';
import { useUserStore } from '../state/user-store';

// jsdom does not implement layout scrolling; stub it so unlocking modals is quiet.
window.scrollTo = (() => undefined) as typeof window.scrollTo;

// A data router builds a Request for every move, and Node's Request refuses the AbortSignal jsdom
// provides. Tests need no abort through it, so the signal is left off.
const NodeRequest = globalThis.Request;
globalThis.Request = class extends NodeRequest {
  constructor(input: RequestInfo | URL, init?: RequestInit) {
    super(input, init ? { ...init, signal: undefined } : init);
  }
} as typeof Request;

// jsdom lacks matchMedia and element scrolling; the composer and auto-scroller call them.
if (!window.matchMedia) {
  window.matchMedia = ((query: string) => ({
    matches: false,
    media: query,
    onchange: null,
    addListener: () => undefined,
    removeListener: () => undefined,
    addEventListener: () => undefined,
    removeEventListener: () => undefined,
    dispatchEvent: () => false,
  })) as unknown as typeof window.matchMedia;
}
// jsdom draws no canvas: the library's sphere gets no context and stays still, without a complaint in the log.
HTMLCanvasElement.prototype.getContext = (() =>
  null) as unknown as typeof HTMLCanvasElement.prototype.getContext;
if (!Element.prototype.scrollTo) {
  Element.prototype.scrollTo = (() => undefined) as unknown as typeof Element.prototype.scrollTo;
}

// Components read the signed-in user and per-user storage keys. Tests run as the admin (which keeps the
// original localStorage key names) unless a test sets another user in its own beforeEach.

const TEST_ADMIN = { id: 'test-admin', email: 'admin@test', role: 'admin' } as const;
beforeEach(() => {
  initUserStorage(TEST_ADMIN);
  useUserStore.setState({ user: TEST_ADMIN, sessionExpired: false });
  // Staged files are kept per chat in a store: start every test with none.
  useAttachmentStore.setState({ lists: {}, doomed: {} });
});
