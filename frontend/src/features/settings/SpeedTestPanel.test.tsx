import { afterEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, screen, waitFor, within } from '@testing-library/react';
import { renderWithProviders } from '../../test/render';
import { abortableSseResponse, sseResponse, sseText } from '../../test/fixtures/sse';
import { SpeedTestPanel } from './SpeedTestPanel';

const models = [{ id: 'A', status: { value: 'loaded' } }];
const turn = [
  { test_status: 'Starting Turn 1 (Current Context: 0/8000)' },
  { choices: [{ delta: { content: 'hi' } }] },
  {
    timings: { prompt_ms: 500, prompt_n: 1000, predicted_ms: 2000, predicted_n: 100 },
    usage: { total_tokens: 1100 },
  },
];

function chooseModel() {
  fireEvent.click(screen.getByRole('combobox', { name: 'Model to test' }));
  fireEvent.click(screen.getByRole('option', { name: /^A\b/ }));
}

async function startRun() {
  chooseModel();
  fireEvent.click(screen.getByRole('button', { name: 'Run' }));
  fireEvent.click(await screen.findByRole('button', { name: 'Run the test' }));
}
const light = () => document.querySelector('.speed-panel__head .statline') as HTMLElement;
const tile = (label: string) => screen.getByText(label).closest('.ui-tile') as HTMLElement;

describe('SpeedTestPanel', () => {
  afterEach(() => vi.unstubAllGlobals());

  it('lists each model on one line with its status', () => {
    renderWithProviders(
      <SpeedTestPanel
        models={[
          {
            id: 'A',
            status: { value: 'loaded' },
            provider: { name: 'llamacpp', kind: 'llamacpp' },
            context_window: 262144,
          },
        ]}
      />,
    );
    fireEvent.click(screen.getByRole('combobox', { name: 'Model to test' }));
    const option = screen.getByRole('option', { name: /^A\b/ });
    expect(within(option).getByText('Loaded')).toBeTruthy();
    expect(within(option).queryByText(/context/)).toBeNull();
  });

  it('asks for confirmation, then runs with the chosen model and context and shows the figures', async () => {
    const fetchMock = vi.fn(async () =>
      sseResponse(sseText([...turn, { test_status: 'Completed: done' }])),
    );
    vi.stubGlobal('fetch', fetchMock);
    renderWithProviders(<SpeedTestPanel models={models} />);
    chooseModel();
    // The number box beside the slider commits on blur.
    const box = screen.getByRole('spinbutton', { name: 'Fill its memory to value' });
    fireEvent.change(box, { target: { value: '8000' } });
    fireEvent.blur(box);
    fireEvent.click(screen.getByRole('button', { name: 'Run' }));
    expect(fetchMock).not.toHaveBeenCalled();
    expect(screen.getByText(/Every loaded model is unloaded first/)).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Run the test' }));
    await waitFor(() => expect(light()).toHaveTextContent('Done · A'));
    expect(screen.getByText('Completed: done')).toBeTruthy();
    const init = (fetchMock.mock.calls[0] as unknown as [string, RequestInit])[1];
    expect(JSON.parse(String(init.body))).toEqual({ model: 'A', target_context_threshold: 8000 });
    expect(within(tile('First word after')).getByText('0.5 s')).toBeTruthy();
    expect(tile('Reading speed')).toHaveTextContent('2,000');
    expect(tile('Reading speed')).toHaveTextContent('tokens a second');
    expect(tile('Writing speed')).toHaveTextContent('50.0');
    // One turn is one point: a line needs two, so no chart is drawn yet.
    expect(screen.queryByRole('img', { name: /Decode speed against context size/ })).toBeNull();
  });

  it('draws the chart once there are two turns, and the bar and percent show how far it is', async () => {
    const second = [
      { test_status: 'Starting Turn 2 (Current Context: 1100/8000)' },
      { choices: [{ delta: { content: 'hi' } }] },
      {
        timings: { prompt_ms: 500, prompt_n: 1000, predicted_ms: 2500, predicted_n: 100 },
        usage: { total_tokens: 2200 },
      },
    ];
    vi.stubGlobal(
      'fetch',
      vi.fn(async (_url: string, init: RequestInit) =>
        abortableSseResponse([...turn, ...second], init.signal as AbortSignal),
      ),
    );
    renderWithProviders(<SpeedTestPanel models={models} />);
    await startRun();
    expect(
      await screen.findByRole('img', { name: /Decode speed against context size/ }),
    ).toBeTruthy();
    expect(screen.getByRole('progressbar', { name: 'Progress' })).toBeTruthy();
    expect(screen.getByText(/^\d+%$/)).toBeTruthy();
    // One main button: Stop while it runs, and Run is not offered beside it.
    expect(screen.getByRole('button', { name: 'Stop' })).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'Run' })).toBeNull();
  });

  it('the bar keeps the memory the run was started with, whatever the slider is moved to', async () => {
    // A second turn begins at 1,100 tokens: that is how far the run is.
    const events = [...turn, { test_status: 'Starting Turn 2 (Current Context: 1100/8000)' }];
    vi.stubGlobal(
      'fetch',
      vi.fn(async (_url: string, init: RequestInit) =>
        abortableSseResponse(events, init.signal as AbortSignal),
      ),
    );
    renderWithProviders(<SpeedTestPanel models={models} />);
    chooseModel();
    const box = screen.getByRole('spinbutton', { name: 'Fill its memory to value' });
    fireEvent.change(box, { target: { value: '8000' } });
    fireEvent.blur(box);
    fireEvent.click(screen.getByRole('button', { name: 'Run' }));
    fireEvent.click(await screen.findByRole('button', { name: 'Run the test' }));
    expect(await screen.findByText('14%', {}, { timeout: 3000 })).toBeTruthy(); // 1,100 of 8,000
    fireEvent.change(box, { target: { value: '2000' } });
    fireEvent.blur(box);
    expect(screen.getByText('14%')).toBeTruthy(); // not 55% of the new amount
  });

  it('cancelling the confirmation starts nothing', () => {
    const fetchMock = vi.fn();
    vi.stubGlobal('fetch', fetchMock);
    renderWithProviders(<SpeedTestPanel models={models} />);
    chooseModel();
    fireEvent.click(screen.getByRole('button', { name: 'Run' }));
    fireEvent.click(screen.getByRole('button', { name: 'Cancel' }));
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it('shows Stop only while running and stops the run', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async (_url: string, init: RequestInit) =>
        abortableSseResponse(turn, init.signal as AbortSignal),
      ),
    );
    renderWithProviders(<SpeedTestPanel models={models} />);
    expect(screen.queryByRole('button', { name: 'Stop' })).toBeNull();
    await startRun();
    fireEvent.click(await screen.findByRole('button', { name: 'Stop' }));
    await waitFor(() => expect(light()).toHaveTextContent('Stopped · A'));
    expect(screen.queryByRole('button', { name: 'Stop' })).toBeNull();
    expect(screen.getByRole('button', { name: 'Run' })).toBeEnabled();
  });

  it('a failed run shows the server error and Run is usable again', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(
        async () => new Response(JSON.stringify({ error: 'Model not found' }), { status: 404 }),
      ),
    );
    renderWithProviders(<SpeedTestPanel models={models} />);
    await startRun();
    expect(await screen.findByRole('alert')).toHaveTextContent(/^Model not found\. Try again\.$/);
    expect(light()).toHaveTextContent('Did not finish · A');
    expect(screen.getByRole('button', { name: 'Run' })).toBeEnabled();
  });

  it('lists stream warnings of a run that carried on', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () =>
        sseResponse(
          sseText([
            { error: 'Failed to fully unload. Proceeding anyway...' },
            ...turn,
            { test_status: 'Completed' },
          ]),
        ),
      ),
    );
    renderWithProviders(<SpeedTestPanel models={models} />);
    await startRun();
    expect(await screen.findByText('Failed to fully unload. Proceeding anyway...')).toBeTruthy();
  });
});
