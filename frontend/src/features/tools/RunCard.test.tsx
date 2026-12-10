import { describe, expect, it } from 'vitest';
import { render, screen } from '@testing-library/react';
import { fullDateTime } from '../../lib/format-time';
import type { CodeRun } from '../../api/filesystem';
import { RunCard } from './RunCard';

const run = (over: Partial<CodeRun> = {}): CodeRun => ({
  id: 'r1',
  chat_id: 'c1',
  language: 'python',
  code: 'print(1)',
  stdin: null,
  stdout: '1\n',
  stderr: null,
  exit_code: 0,
  execution_time_ms: 5,
  timed_out: 0,
  created_at: null,
  ...over,
});

describe('RunCard outcome', () => {
  it.each([
    [{}, 'Passed'],
    [{ exit_code: 2 }, 'Errors'],
    [{ exit_code: null }, 'Errors'],
    [{ timed_out: 1, exit_code: null }, 'Timed out'],
  ] as Array<[Partial<CodeRun>, string]>)('%j is labelled %s', (over, label) => {
    render(<RunCard run={run(over)} />);
    expect(screen.getByText(label)).toBeTruthy();
  });

  it('puts output and errors in separate named groups, omits empty ones, and keeps a one-line code out of view', () => {
    const full = render(<RunCard run={run({ stderr: 'oops' })} />);
    expect(screen.getByRole('group', { name: 'Output' }).textContent).toBe('1\n');
    expect(screen.getByRole('group', { name: 'Errors' }).textContent).toBe('oops');
    // The one line of code is the card's name; there is no separate block for it.
    expect(screen.queryByRole('group', { name: 'Code' })).toBeNull();
    full.unmount();
    render(<RunCard run={run({ stdout: null })} />);
    expect(screen.queryByRole('group', { name: 'Output' })).toBeNull();
    expect(screen.queryByRole('group', { name: 'Errors' })).toBeNull();
  });

  it('reads a time that already carries a zone', () => {
    const view = render(<RunCard run={run({ created_at: '2026-11-10T08:06:20Z' })} />);
    expect(view.container.querySelector('time')?.getAttribute('datetime')).toBe(
      '2026-11-10T08:06:20Z',
    );
    view.unmount();
    const offset = render(<RunCard run={run({ created_at: '2026-11-10T10:06:20+02:00' })} />);
    const time = offset.container.querySelector('time') as HTMLTimeElement;
    expect(time.getAttribute('datetime')).toBe('2026-11-10T10:06:20+02:00');
    expect(time.textContent).toBe(fullDateTime('2026-11-10T10:06:20+02:00'));
  });

  it("shows the time in the reader's own zone and keeps the raw value for machines; an unreadable value is shown as is", () => {
    const view = render(<RunCard run={run({ created_at: '2026-11-10 08:06:20' })} />);
    const time = view.container.querySelector('time') as HTMLTimeElement;
    expect(time.getAttribute('datetime')).toBe('2026-11-10T08:06:20Z');
    expect(time.textContent).not.toBe('2026-11-10 08:06:20');
    view.unmount();
    const odd = render(<RunCard run={run({ created_at: 'yesterday' })} />);
    expect(Array.from(odd.container.querySelectorAll('.code-run__meta')).at(-1)?.textContent).toBe(
      'yesterday',
    );
  });

  it('is a flat card: the first line of code, a light and a word for how it ended, the output in view', () => {
    const { container } = render(
      <RunCard run={run({ code: '\n# sum\nprint(1)', execution_time_ms: 2500 })} />,
    );
    expect(container.querySelector('.code-run__line')?.textContent).toBe('sum');
    expect(container.querySelector('.code-run__line--name')).toBeTruthy();
    expect(container.querySelector('.code-run__head')).toHaveTextContent('Passed');
    expect(screen.getByText('2.5 s')).toBeTruthy();
    expect(screen.getByRole('group', { name: 'Output' })).toBeTruthy();
    // More than a line of code is one press away.
    expect(container.querySelector('.code-run__code summary')?.textContent).toBe('Code');
    expect(container.querySelector('.code-run__code pre')?.textContent).toBe('\n# sum\nprint(1)');
  });
});
