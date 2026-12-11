import { Button, Modal, PHONE_QUERY, Steps, useMediaQuery } from '@archit342000/console-react';
import { durationLabel } from '../../lib/format-time';
import { CLARIFICATION_TOOL, parseClarification } from '../../lib/clarification';
import { toolDetail, type TimelineItem } from '../../lib/thought-timeline';
import { friendlyToolName } from './tool-names';

type StepRow = { label: string; state: 'done' | 'now' | 'todo'; figure?: string };

/** Tool calls of a timeline in order, those inside a helper's group included. */
function toolsIn(items: TimelineItem[]): Array<Extract<TimelineItem, { kind: 'tool' }>> {
  return items.flatMap((item) =>
    item.kind === 'tool' ? [item] : item.kind === 'group' ? toolsIn(item.items) : [],
  );
}

/** The latest thought, in a few words: the reasoning text of the box, as the note under the steps. */
function noteOf(items: TimelineItem[]): string {
  for (const item of [...items].reverse()) {
    if (item.kind === 'reasoning') return item.text.trim();
  }
  return '';
}

/**
 * The thought process in a small window on a computer and a full-screen layer on a phone (rule book 14.3): each step ticked in order, the one being worked
 * on with the working dots, the answer last, and a short note. The folded box holds each tool's own detail.
 */
export function ThoughtFullView({
  open,
  onClose,
  items,
  active = false,
  runningSeconds,
  tookSeconds,
}: {
  open: boolean;
  onClose: () => void;
  items: TimelineItem[];
  /** The reply is still being written. */
  active?: boolean;
  /** How long the live reply has been running, in seconds: the figure of the step being worked on. */
  runningSeconds?: number;
  /** How long the saved reply took, in seconds. */
  tookSeconds?: number | null;
}) {
  // The folded box does not count a question put to the person as a tool, but it is a step of the
  // reply: "Asked: …" with how long the answer took.
  const steps: StepRow[] = toolsIn(items).map((tool) => {
    const asked = tool.name === CLARIFICATION_TOOL;
    const detail = asked ? parseClarification('', tool.args).question : toolDetail(tool.args);
    const name = asked ? 'Asked' : friendlyToolName(tool.name);
    return {
      label: detail ? `${name}: ${detail}` : name,
      // A call with no answer is in progress only while the reply is still being written.
      state: tool.result === null && active ? 'now' : 'done',
      figure:
        typeof tool.seconds === 'number'
          ? durationLabel(tool.seconds)
          : tool.result === null && active && typeof runningSeconds === 'number'
            ? durationLabel(runningSeconds)
            : undefined,
    };
  });
  steps.push({
    label: 'Answer',
    state: active ? 'todo' : 'done',
    figure: !active && typeof tookSeconds === 'number' ? durationLabel(tookSeconds) : undefined,
  });
  // Steps are keyed by their words, so two calls of the same tool and detail stay apart.
  const keyed = steps.map((s, i) => ({ ...s, label: s.label + '​'.repeat(i) }));
  const note = noteOf(items);
  const phone = useMediaQuery(PHONE_QUERY);
  return (
    <Modal
      open={open}
      onClose={onClose}
      title="Thought process"
      maxWidth={600}
      variant={phone ? 'window' : 'popup'}
      hideClose={!phone}
      rule="solid"
      topBar={phone}
      footer={
        phone ? undefined : (
          <Button variant="ghost" onClick={onClose}>
            Close
          </Button>
        )
      }
    >
      <div className="thought-full-view">
        <Steps steps={keyed} working={active} />
        {note ? <p className="thought-full-view__note">{note}</p> : null}
      </div>
    </Modal>
  );
}
