import { StatusLight } from '@archit342000/console-react';
import type { CodeRun } from '../../api/filesystem';
import { fullDateTime } from '../../lib/format-time';
import { languageLabel } from '../../lib/labels';

type Tone = 'ok' | 'bad' | 'warn';

/** "Passed", "Errors" or "Timed out": how a run ended, the words of the hand-off. */
function outcome(run: CodeRun): { label: string; tone: Tone } {
  if (run.timed_out) return { label: 'Timed out', tone: 'warn' };
  if (run.exit_code === 0) return { label: 'Passed', tone: 'ok' };
  return { label: 'Errors', tone: 'bad' };
}

/** How long a run took: milliseconds under a second, seconds above. */
function took(ms: number): string {
  return ms < 1000 ? `${ms} ms` : `${(ms / 1000).toFixed(1)} s`;
}

/** SQLite times have no zone and are UTC; a value that already names a zone is used as it is. */
function runIso(value: string): string {
  const hasZone = /(Z|[+-]\d{2}:?\d{2})$/i.test(value);
  return `${value.replace(' ', 'T')}${hasZone ? '' : 'Z'}`;
}

function RunTime({ value }: { value: string }) {
  const iso = runIso(value);
  const shown = fullDateTime(iso);
  if (!shown) return <span className="dat keep code-run__meta">{value}</span>;
  return (
    <time className="dat keep code-run__meta" dateTime={iso}>
      {shown}
    </time>
  );
}

/** A first line that is a comment names the run ("// login.spec.ts"): the name without its marker, or null. */
function runName(firstLine: string): string | null {
  const m = /^(?:\/\/+|#+|--|\/\*+|\*)\s*(.+?)\s*(?:\*\/)?$/.exec(firstLine.trim());
  return m?.[1] ?? null;
}

/**
 * One code run as a flat card (rule book 14.7): what was run, a light and a word for how it ended, and
 * what it printed (labelled Output, also when it is an error), all in view. The code itself is one press away when it is more than a line.
 */
export function RunCard({ run }: { run: CodeRun }) {
  const { label, tone } = outcome(run);
  const lines = run.code.split('\n').filter((line) => line.trim());
  const firstLine = lines[0] ?? '';
  const name = runName(firstLine);
  return (
    <article className="code-run">
      <div className="code-run__head">
        <span className={name ? 'code-run__line code-run__line--name' : 'code-run__line'}>
          {name ?? firstLine.trim()}
        </span>
        <StatusLight label={label} tone={tone} />
      </div>
      {/* As drawn, a card shows no language, time or date line; screen readers still get it. */}
      <div className="code-run__metas visually-hidden">
        <span className="code-run__language">{languageLabel(run.language)}</span>
        {run.execution_time_ms !== null ? (
          <span className="dat keep code-run__meta">{took(run.execution_time_ms)}</span>
        ) : null}
        {run.created_at ? <RunTime value={run.created_at} /> : null}
      </div>
      {lines.length > 1 ? (
        <details className="code-run__code">
          <summary>Code</summary>
          <div role="group" aria-label="Code" data-label="Code" className="code-run__group">
            <pre className="font-mono code-run__block code-run__block--code">{run.code}</pre>
          </div>
        </details>
      ) : null}
      {run.stdout ? (
        <div role="group" aria-label="Output" data-label="Output" className="code-run__group">
          <pre className="font-mono code-run__block">{run.stdout}</pre>
        </div>
      ) : null}
      {run.stderr ? (
        <div role="group" aria-label="Errors" data-label="Output" className="code-run__group">
          <pre className="font-mono code-run__block code-run__block--error">{run.stderr}</pre>
        </div>
      ) : null}
    </article>
  );
}
