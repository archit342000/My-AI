import type { StatusTone } from '@archit342000/console-react';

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

/** "1.8 s", or "420 ms" for a quick run. */
export function runTime(ms: number): string {
  const whole = Math.round(ms);
  return whole < 1000 ? `${whole} ms` : `${(whole / 1000).toFixed(1)} s`;
}
