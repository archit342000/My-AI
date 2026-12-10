import { useState } from 'react';
import { Button, ThoughtProcess } from '@archit342000/console-react';
import { useThoughtStore } from '../../state/thought-store';
import { toolCount, type TimelineItem } from '../../lib/thought-timeline';
import { durationLabel } from '../../lib/format-time';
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
  status,
  tookSeconds,
}: {
  turnKey: string;
  items: TimelineItem[];
  active: boolean;
  status: string | null;
  /** How long the saved reply took, in seconds; none for a live one. */
  tookSeconds?: number | null;
}) {
  const expanded = useThoughtStore((s) => Boolean(s.expanded[turnKey]));
  const toggle = useThoughtStore((s) => s.toggle);
  const [fullView, setFullView] = useState(false);
  const took = !active && typeof tookSeconds === 'number' ? durationLabel(tookSeconds) : undefined;
  return (
    <>
      <ThoughtProcess
        busy={active}
        activity={status ?? undefined}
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
                onClick={() => setFullView(true)}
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
      <ThoughtFullView open={fullView} onClose={() => setFullView(false)} items={items} />
    </>
  );
}
