import type { StatusTone } from '@archit342000/console-react';
import { runDurationLabel } from '../../lib/format-time';

export interface RunResult {
  state: 'running' | 'done' | 'failed';
  /** What the run printed, or why it could not run. */
  text: string;
  /** How long the run took, in milliseconds (known once it has ended). */
  ms?: number;
}

/**
 * The word for a finished run. The run service answers with text only: an answer that starts with
 * `Error:` is a failed run, and one of those that also says it timed out is a timeout. A script that
 * prints those words but ends well stays Passed.
 */
export function runWord(run: RunResult): { word: string; tone: StatusTone } {
  if (run.state === 'running') return { word: 'Running', tone: 'neutral' };
  if (run.state === 'done') return { word: 'Passed', tone: 'ok' };
  return /^Error:/.test(run.text) && /timed out/i.test(run.text)
    ? { word: 'Timed out', tone: 'warn' }
    : { word: 'Errors', tone: 'bad' };
}

/** "1.8 s", or "0.4 s" for a quick run (rule book Part 9). */
export function runTime(ms: number): string {
  return runDurationLabel(ms);
}
