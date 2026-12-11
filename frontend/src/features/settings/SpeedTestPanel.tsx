import { useState } from 'react';
import { Icon } from '../../components/icons/Icon';
import {
  Button,
  Card,
  ConfirmDialog,
  Input,
  Line,
  Notice,
  Progress,
  Select,
  StatusLight,
  Tile,
  type StatusTone,
} from '@archit342000/console-react';
import { modelSelectOptions, type ModelLike } from '../../lib/model-options';
import { chartLabels } from '../../lib/speed-test';
import { SettingRow, SettingsGroup } from './forms';
import { useSpeedTest, type SpeedTestPhase } from './useSpeedTest';

const MIN_CONTEXT = 1_000;
const MAX_CONTEXT = 1_000_000;
const DEFAULT_CONTEXT = 128_000;

const PHASE: Record<Exclude<SpeedTestPhase, 'idle'>, { word: string; tone: StatusTone }> = {
  running: { word: 'Testing', tone: 'neutral' },
  done: { word: 'Done', tone: 'ok' },
  stopped: { word: 'Stopped', tone: 'warn' },
  failed: { word: 'Did not finish', tone: 'bad' },
};

const whole = (n: number) => Math.round(n).toLocaleString('en-GB');

/** What went wrong and what to do: the test's own message, then the way on. */
const failedRun = (message: string) => `${message.replace(/[.\s]+$/, '')}. Try again.`;

/**
 * The speed test: fills a model's memory step by step and times each step. One main button runs it (and
 * stops it), a bar shows how far it is, three figures and a chart fill in as it goes.
 */
export function SpeedTestPanel({ models }: { models: ModelLike[] }) {
  const [target, setTarget] = useState('');
  const [context, setContext] = useState(DEFAULT_CONTEXT);
  const [amount, setAmount] = useState(String(DEFAULT_CONTEXT));
  const [confirming, setConfirming] = useState(false);
  const [tested, setTested] = useState('');
  // The amount the running test was started with: the bar measures against it, whatever the box says now.
  const [ranTo, setRanTo] = useState(DEFAULT_CONTEXT);
  const { phase, state, error, run, stop } = useSpeedTest();
  // The box keeps what is typed until it is left; then the amount is rounded and held to the range.
  const commitAmount = () => {
    const n = Number(amount);
    const next =
      Number.isFinite(n) && amount.trim() !== ''
        ? Math.min(MAX_CONTEXT, Math.max(MIN_CONTEXT, Math.round(n)))
        : context;
    setContext(next);
    setAmount(String(next));
  };
  const running = phase === 'running';
  const done = Math.min(1, state.contextTokens / ranTo);

  return (
    <>
      <SettingsGroup label="Speed test">
        <SettingRow
          label="Model to test"
          hint="A model on this server. It is loaded alone and its answers are timed."
          wide
        >
          {({ id }) => (
            <Select
              id={id}
              aria-label="Model to test"
              placeholder="Choose a model"
              searchable
              searchPlaceholder="Search models"
              value={target}
              options={modelSelectOptions(models, { detail: false })}
              onChange={setTarget}
            />
          )}
        </SettingRow>
        <SettingRow
          label="Fill its memory to"
          hint="In tokens. The test stops when it gets there."
          wide
        >
          {({ id, hintId }) => (
            <Input
              id={id}
              aria-describedby={hintId}
              className="set-num"
              type="number"
              min={MIN_CONTEXT}
              max={MAX_CONTEXT}
              step={1000}
              value={amount}
              onChange={(e) => setAmount(e.target.value)}
              onBlur={commitAmount}
              onKeyDown={(e) => e.key === 'Enter' && commitAmount()}
            />
          )}
        </SettingRow>
      </SettingsGroup>

      <div className="speed-action">
        {running ? (
          <>
            <Button variant="primary" onClick={stop}>
              <Icon name="stop" size={16} />
              Stop
            </Button>
            <Progress value={done} label="Progress" className="speed-action__bar" />
            <span className="dat speed-action__percent">{`${Math.round(done * 100)}%`}</span>
          </>
        ) : (
          <Button
            variant="primary"
            disabled={!target}
            reason="Choose a model first"
            onClick={() => setConfirming(true)}
          >
            Run
          </Button>
        )}
      </div>

      {phase !== 'idle' ? (
        <div className="speed-panel">
          {/* While it runs the button row and the tiles say it all; the words stay for assistive tech. */}
          <div className={`speed-panel__head${running ? ' speed-panel__quiet' : ''}`}>
            <StatusLight
              label={`${PHASE[phase].word} · ${tested}`}
              tone={PHASE[phase].tone}
              busy={running}
            />
          </div>
          {state.status ? (
            <p
              className={`ui-hint speed-panel__status${running ? ' speed-panel__quiet' : ''}`}
              role="status"
            >
              {state.status}
            </p>
          ) : null}
          <div className="speed-tiles">
            <Tile label="First word after" value={`${(state.avgTtftMs / 1000).toFixed(1)} s`} />
            <Tile
              label="Reading speed"
              value={whole(state.avgPrefillTps)}
              change="tokens a second"
            />
            <Tile
              label="Writing speed"
              value={state.avgDecodeTps.toFixed(1)}
              change="tokens a second"
            />
          </div>
          {state.points.length > 1 ? (
            <Card flat>
              <span className="sec">Decode speed against context size</span>
              <Line
                name="Decode speed against context size"
                values={state.points.map((p) => p.decodeTps)}
                labels={chartLabels(state.points)}
              />
            </Card>
          ) : null}
          {state.warnings.length > 0 && phase !== 'failed' ? (
            <ul className="ui-hint speed-panel__warnings">
              {state.warnings.map((w, i) => (
                <li key={i}>{w}</li>
              ))}
            </ul>
          ) : null}
        </div>
      ) : null}
      {error ? <Notice tone="bad">{failedRun(error)}</Notice> : null}
      <ConfirmDialog
        open={confirming}
        title="Run the speed test?"
        message="Every loaded model is unloaded first, then this one is loaded and tested until its memory is filled to the amount chosen."
        confirmLabel="Run the test"
        onCancel={() => setConfirming(false)}
        onConfirm={() => {
          setConfirming(false);
          setTested(target);
          setRanTo(context);
          run(target, context);
        }}
      />
    </>
  );
}
