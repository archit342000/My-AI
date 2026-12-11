import { useRef } from 'react';
import { Button, ThoughtProcess } from '@archit342000/console-react';
import { useThoughtStore } from '../../state/thought-store';
import { toolCount, type TimelineItem } from '../../lib/thought-timeline';
import { durationLabel } from '../../lib/format-time';
import { useElapsed } from '../../hooks/useElapsed';
import { TimelineEntry } from './TimelineEntry';
import { ThoughtFullView } from './ThoughtFullView';

/**
 * The Thought process box of one reply (rule book 14.3): the library's `ThoughtProcess`, one
 * folded box holding the reply's thoughts and tool calls in the order they happened, shut to begin
 * with. While the reply is written its head says "Thinking…" with the latest activity; afterwards
 * "Thought process", how many tools were used and how long it took. Whether the box is open lives
 * in the thought store under `turnKey`, so it survives the swap from the live row to the saved one.
 */
export function ThoughtBox({
  turnKey,
  items,
  active,
  waiting = false,
  status,
  tookSeconds,
}: {
  turnKey: string;
  items: TimelineItem[];
  active: boolean;
  /** The reply is waiting for the person's answer: nothing is being worked on, so the head is not busy. */
  waiting?: boolean;
  status: string | null;
  /** How long the saved reply took, in seconds; none for a live one. */
  tookSeconds?: number | null;
}) {
  const expanded = useThoughtStore((s) => Boolean(s.expanded[turnKey]));
  const toggle = useThoughtStore((s) => s.toggle);
  // The small window's open flag lives in the store too: the live row is replaced by the saved one when the turn ends.
  const fullView = useThoughtStore((s) => Boolean(s.full[turnKey]));
  const setFull = useThoughtStore((s) => s.setFull);
  const wrap = useRef<HTMLDivElement>(null);
  const elapsed = useElapsed(active);
  const took = active
    ? durationLabel(elapsed)
    : typeof tookSeconds === 'number'
      ? durationLabel(tookSeconds)
      : undefined;
  return (
    <div ref={wrap} className="thought-wrap">
      <ThoughtProcess
        busy={active && !waiting}
        activity={active && !waiting ? (status ?? undefined) : undefined}
        toolsUsed={toolCount(items)}
        took={took}
        open={expanded}
        onToggle={() => toggle(turnKey)}
      >
        <div className="activity-feed">
          {items.length > 0 ? (
            <div className="thought-actions">
              <Button
                variant="ghost"
                size="sm"
                className="thought-full-view-btn"
                onClick={() => {
                  // The window stands over a folded box, as drawn; closing it leaves the box folded.
                  if (expanded) toggle(turnKey);
                  setFull(turnKey, true);
                }}
              >
                Open bigger
              </Button>
            </div>
          ) : null}
          {items.map((item) => (
            <TimelineEntry key={item.key} item={item} />
          ))}
        </div>
      </ThoughtProcess>
      <ThoughtFullView
        open={fullView}
        onClose={() => {
          setFull(turnKey, false);
          // "Open bigger" folded the box, so its button is gone: focus goes to the box's head instead.
          requestAnimationFrame(() =>
            wrap.current?.querySelector<HTMLElement>('.ui-fold__head')?.focus(),
          );
        }}
        items={items}
        active={active}
        runningSeconds={elapsed}
        tookSeconds={tookSeconds}
      />
    </div>
  );
}
