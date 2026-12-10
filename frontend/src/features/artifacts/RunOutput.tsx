import { IconButton, StatusLight } from '@archit342000/console-react';
import { runTime, runWord, type RunResult } from './run-result';

/** The strip docked under the editor that shows what a run printed. */
export function RunOutput({ run, onClose }: { run: RunResult; onClose: () => void }) {
  const { word, tone } = runWord(run);
  return (
    <section className="fb-out" aria-label="Run output">
      <div className="fb-out__head">
        <StatusLight label={word} tone={tone} busy={run.state === 'running'} />
        <span className="fb-out__tools">
          {run.ms !== undefined && run.state !== 'running' ? (
            <span className="dat keep fb-out__time">{runTime(run.ms)}</span>
          ) : null}
          <IconButton icon="close" size="sm" label="Close the output" onClick={onClose} />
        </span>
      </div>
      <p className="dat keep fb-out__label">Output</p>
      {/* Focusable so a long output can be scrolled from the keyboard. */}
      <pre className="fb-out__text" tabIndex={0} data-keep-scroll>
        {run.state === 'running' ? '' : run.text || 'It printed nothing.'}
      </pre>
    </section>
  );
}
