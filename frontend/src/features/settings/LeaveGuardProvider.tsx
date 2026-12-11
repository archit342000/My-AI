import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { useBlocker, useNavigate } from 'react-router';
import {
  ConfirmDialog,
  PHONE_QUERY,
  pushBackLayer,
  useMediaQuery,
} from '@archit342000/console-react';
import { LeaveGuardContext, type LeaveGuard } from './LeaveGuardContext';

/** How long to wait for the history change a released back layer causes, if it never reports one. */
const SETTLE_MS = 150;

/** Waits for the next history change (or a short time), so a move never overlaps a layer's own step. */
function historySettled(): Promise<void> {
  return new Promise((resolve) => {
    const done = () => {
      window.clearTimeout(timer);
      window.removeEventListener('popstate', done);
      resolve();
    };
    const timer = window.setTimeout(done, SETTLE_MS);
    window.addEventListener('popstate', done, { once: true });
  });
}

/**
 * Asks before a changed form is lost. One flag, one question, one mechanism per viewport:
 * - a computer: the router's blocker stops every move while a form is changed (in-app Back and Escape, and
 *   the browser's own Back and forward);
 * - a phone: a sticky back layer turns the system's Back into the question, and the page's own moves ask
 *   through `leave`;
 * - both: moves that are not navigation ask through `ask`, and a reload gets the browser's own prompt.
 * Nothing switches while a form is changed: the layout (and so the mechanism) keeps the viewport it had.
 */
export function LeaveGuardProvider({ children }: { children: ReactNode }) {
  const live = useMediaQuery(PHONE_QUERY);
  const navigate = useNavigate();
  // Every form that holds changes, by name: the page is changed while any of them is.
  const [sources, setSources] = useState<ReadonlySet<string>>(new Set());
  const dirty = sources.size > 0;
  // The same set, readable in the very tick a form changes or closes (the router's blocker reads it).
  const sourcesRef = useRef<ReadonlySet<string>>(sources);
  const [moving, setMoving] = useState(false);
  const movingRef = useRef(false);
  const [held, setHeld] = useState<boolean | null>(null);
  const [pending, setPending] = useState<{ run: () => void } | null>(null);
  const phone = held ?? live;
  const release = useRef<(() => void) | null>(null);

  // `setDirty` must keep its identity (a form clears itself when it changes), so it reads the viewport here.
  const liveRef = useRef(live);
  useEffect(() => {
    liveRef.current = live;
  }, [live]);
  const setDirty = useCallback((source: string, next: boolean) => {
    const prev = sourcesRef.current;
    if (prev.has(source) !== next) {
      const copy = new Set(prev);
      if (next) copy.add(source);
      else copy.delete(source);
      sourcesRef.current = copy;
      setSources(copy);
    }
    // The layout keeps the viewport it had when the first form changed.
    if (next) setHeld((h) => h ?? liveRef.current);
  }, []);
  useEffect(() => {
    if (!dirty) setHeld(null);
  }, [dirty]);

  // A computer: the router's blocker. It reads refs, so a form that has just been cleared is not held back.
  const phoneRef = useRef(phone);
  phoneRef.current = phone;
  const blocker = useBlocker(
    useCallback(() => sourcesRef.current.size > 0 && !phoneRef.current, []),
  );

  /** Lets go of the layer, waits for its history step to settle, then runs the move. */
  const releaseThen = useCallback(async (move: () => void) => {
    const free = release.current;
    if (free) {
      free();
      await historySettled();
    }
    move();
  }, []);

  // The system's Back asks, and on Discard goes where Back would have gone.
  const navigateRef = useRef(navigate);
  useEffect(() => {
    navigateRef.current = navigate;
  }, [navigate]);

  // A phone: a sticky layer while a form is changed; keeping the form leaves it armed for the next Back.
  useEffect(() => {
    if (!dirty || !phone) return undefined;
    let done = false;
    const free = pushBackLayer(
      () => setPending({ run: () => void releaseThen(() => void navigateRef.current(-1)) }),
      { sticky: true },
    );
    const once = () => {
      if (done) return;
      done = true;
      free();
    };
    release.current = once;
    return () => {
      once();
      release.current = null;
    };
  }, [dirty, phone, releaseThen]);

  // A reload or a closed tab gets the browser's own prompt while a form is changed.
  useEffect(() => {
    if (!dirty) return undefined;
    const onUnload = (e: BeforeUnloadEvent) => e.preventDefault();
    window.addEventListener('beforeunload', onUnload);
    return () => window.removeEventListener('beforeunload', onUnload);
  }, [dirty]);

  const proceedOwn = useCallback(
    (source: string, move: () => void) => {
      if (movingRef.current) return;
      movingRef.current = true;
      setMoving(true);
      setDirty(source, false);
      void releaseThen(move).finally(() => {
        movingRef.current = false;
        setMoving(false);
      });
    },
    [setDirty, releaseThen],
  );

  const guard = useMemo<LeaveGuard>(
    () => ({
      dirty,
      setDirty,
      phone,
      moving,
      proceed: proceedOwn,
      ask: (proceed) => {
        if (movingRef.current) return;
        if (dirty) setPending({ run: proceed });
        else proceed();
      },
      leave: (proceed) => {
        if (movingRef.current) return;
        if (!dirty || !phone) return proceed();
        setPending({ run: () => void releaseThen(proceed) });
      },
    }),
    [dirty, phone, moving, setDirty, proceedOwn, releaseThen],
  );

  const blocked = blocker.state === 'blocked';
  return (
    <LeaveGuardContext.Provider value={guard}>
      {children}
      <ConfirmDialog
        open={pending !== null || blocked}
        title="Discard your changes?"
        message="What you changed will be lost."
        confirmLabel="Discard changes"
        onCancel={() => {
          setPending(null);
          if (blocked) blocker.reset();
        }}
        onConfirm={() => {
          const move = pending;
          setPending(null);
          // The question that was open first is the one being answered: a Back pressed meanwhile is dropped.
          if (move) {
            move.run();
            if (blocked) blocker.reset();
          } else if (blocked) {
            // The move leaves every changed form behind: none of them holds changes any more.
            sourcesRef.current = new Set();
            setSources(sourcesRef.current);
            blocker.proceed();
          }
        }}
      />
    </LeaveGuardContext.Provider>
  );
}
