import { useCallback, useEffect, useRef, useState, type RefObject } from 'react';
import { createFollowController } from '../../lib/scroll';

/** A chat opens at its start while its content is no taller than this many screens. */
export const SHORT_CHAT = 1.5;

/**
 * Keeps a scroll container pinned to its bottom while content streams in.
 *
 * - Pinned is re-measured on scroll events only, so growth never unpins the reader.
 * - A ResizeObserver on every direct child follows growth while pinned.
 * - A window or visual-viewport resize (keyboard) re-scrolls to the end while pinned.
 * - `chatId` change and a new `forceKey` (a sent message) re-pin and scroll to the end, except that a chat
 *   that is opened and holds little more than one screen rests at its start (as drawn: your first message
 *   whole under the header). That rest lasts until the person scrolls, types or sends, or the conversation
 *   grows past `SHORT_CHAT` screens, which is a long chat that opens at its end.
 * - `pinned` lets the caller show a "Jump to latest" control while the reader is away.
 */
export function useAutoFollow(
  ref: RefObject<HTMLElement | null>,
  chatId: string,
  forceKey: unknown,
): { pinned: boolean; jumpToLatest: () => void } {
  const follow = useRef(createFollowController());
  const [pinned, setPinned] = useState(true);

  // True from opening a chat until the person acts or the chat proves long.
  const opening = useRef(true);

  const scrollToEnd = useCallback(() => {
    const el = ref.current;
    if (!el) return;
    // `instant` overrides the legacy `scroll-behavior: smooth` on the list, so following keeps up.
    requestAnimationFrame(() => el.scrollTo({ top: el.scrollHeight, behavior: 'instant' }));
  }, [ref]);

  /** Where growth leaves the view: the start of a short chat just opened, else the end. */
  const settle = useCallback(() => {
    const el = ref.current;
    if (!el) return;
    if (!opening.current) return scrollToEnd();
    requestAnimationFrame(() => {
      if (opening.current && el.scrollHeight <= el.clientHeight * SHORT_CHAT)
        el.scrollTo({ top: 0, behavior: 'instant' });
      else {
        opening.current = false;
        el.scrollTo({ top: el.scrollHeight, behavior: 'instant' });
      }
    });
  }, [ref, scrollToEnd]);

  // The person's own hand on the transcript ends the rest at the start.
  useEffect(() => {
    const el = ref.current;
    if (!el) return undefined;
    const done = () => {
      opening.current = false;
    };
    const events = ['wheel', 'touchstart', 'keydown'] as const;
    for (const type of events) el.addEventListener(type, done, { passive: true });
    return () => {
      for (const type of events) el.removeEventListener(type, done);
    };
  }, [ref]);

  useEffect(() => {
    const el = ref.current;
    if (!el) return undefined;
    const onScroll = () => setPinned(follow.current.observeScroll(el));
    el.addEventListener('scroll', onScroll, { passive: true });
    return () => el.removeEventListener('scroll', onScroll);
  }, [ref]);

  // The window or the visual viewport changes size (the on-screen keyboard opens or closes, the phone rotates): a
  // reader who was at the bottom stays there. The scroll waits two frames so the transcript's new bottom padding
  // (`--keyboard-offset`) has been applied and laid out when the scroll height is read.
  useEffect(() => {
    const el = ref.current;
    if (!el) return undefined;
    let frames: number[] = [];
    const onResize = () => {
      if (!follow.current.isPinned() || opening.current) return;
      frames.forEach(cancelAnimationFrame);
      const first = requestAnimationFrame(() => {
        frames.push(
          requestAnimationFrame(() => el.scrollTo({ top: el.scrollHeight, behavior: 'instant' })),
        );
      });
      frames = [first];
    };
    const visual = window.visualViewport;
    window.addEventListener('resize', onResize);
    visual?.addEventListener('resize', onResize);
    return () => {
      window.removeEventListener('resize', onResize);
      visual?.removeEventListener('resize', onResize);
      frames.forEach(cancelAnimationFrame);
    };
  }, [ref]);

  // Children change identity during streaming, so re-attach on every render (cheap: a few nodes).
  useEffect(() => {
    const el = ref.current;
    if (!el || typeof ResizeObserver === 'undefined') return undefined;
    const observer = new ResizeObserver(() => {
      if (follow.current.isPinned()) settle();
    });
    for (const child of Array.from(el.children)) observer.observe(child);
    return () => observer.disconnect();
  });

  const firstRun = useRef(true);
  useEffect(() => {
    if (firstRun.current) {
      firstRun.current = false;
      return;
    }
    opening.current = false;
    follow.current.force();
    setPinned(true);
    scrollToEnd();
  }, [forceKey, scrollToEnd]);

  // A chat opened with a message already on its way (just sent from the start page) is followed from the first line.
  const sending = useRef(forceKey != null);
  sending.current = forceKey != null;
  useEffect(() => {
    opening.current = !sending.current;
    follow.current.force();
    setPinned(true);
    settle();
  }, [chatId, settle]);

  const jumpToLatest = useCallback(() => {
    opening.current = false;
    follow.current.force();
    setPinned(true);
    scrollToEnd();
  }, [scrollToEnd]);

  return { pinned, jumpToLatest };
}
