import { subscribeSphere } from '@archit342000/console-sphere';
import { beforeEach, describe, expect, it } from 'vitest';
import { emptyLiveTurn } from '../features/chat/stream-reducer';
import { useStreamStore } from './stream-store';

const idle = {
  chatId: null,
  live: null,
  pending: null,
  interrupted: null,
  controller: null,
  stopping: false,
};

describe('stream store', () => {
  beforeEach(() => useStreamStore.setState(idle));

  it('start puts a chat in flight and clears an earlier interrupted turn and the stopping flag', () => {
    useStreamStore.setState({
      interrupted: { chatId: 'c1', live: emptyLiveTurn(), kind: 'stopped', message: null },
      stopping: true,
    });
    const controller = new AbortController();
    useStreamStore
      .getState()
      .start('c1', { text: 'hi', images: [], files: [], ordinal: 1 }, controller);
    expect(useStreamStore.getState()).toMatchObject({
      chatId: 'c1',
      pending: { text: 'hi' },
      controller,
      interrupted: null,
      live: null,
      stopping: false,
    });
  });

  it('start turns the sphere pulse on and finish turns it off, also after a stop', () => {
    // Other tests reset the store without finishing a turn: start from an idle pulse.
    useStreamStore.getState().finish();
    const seen: boolean[] = [];
    const off = subscribeSphere((signal) => {
      if (signal.type === 'busy') seen.push(signal.busy);
    });
    useStreamStore.getState().start('c1', null, new AbortController());
    useStreamStore.getState().setStopping(true);
    useStreamStore.getState().finish();
    off();
    // The first entry is the state delivered at subscription (idle).
    expect(seen).toEqual([false, true, false]);
  });

  it('update replaces the live turn', () => {
    const live = { ...emptyLiveTurn(), model: 'm' };
    useStreamStore.getState().update(live);
    expect(useStreamStore.getState().live).toBe(live);
  });

  it('interrupt closes a question the turn was waiting on, so nothing can answer it afterwards', () => {
    const asking = {
      ...emptyLiveTurn(),
      pendingRequest: { id: 'q1', question: 'Which?', options: ['A'] },
    };
    useStreamStore.setState({ chatId: 'c1', live: asking });
    useStreamStore
      .getState()
      .interrupt({ chatId: 'c1', live: asking, kind: 'stopped', message: null });
    expect(useStreamStore.getState().live?.pendingRequest).toBeNull();
    expect(useStreamStore.getState().interrupted?.live.pendingRequest).toBeNull();
    expect(useStreamStore.getState().interrupted?.chatId).toBe('c1');
  });

  it('interrupt keeps the partial reply while the turn is still in flight', () => {
    useStreamStore.getState().start('c1', null, new AbortController());
    useStreamStore
      .getState()
      .interrupt({ chatId: 'c1', live: emptyLiveTurn(), kind: 'error', message: 'boom' });
    expect(useStreamStore.getState().chatId).toBe('c1');
    expect(useStreamStore.getState().interrupted).toMatchObject({ kind: 'error', message: 'boom' });
  });

  it('setStopping marks the stop as in progress', () => {
    useStreamStore.getState().start('c1', null, new AbortController());
    useStreamStore.getState().setStopping(true);
    expect(useStreamStore.getState().stopping).toBe(true);
  });

  it('finish makes the store idle, clears stopping and keeps the interrupted turn', () => {
    useStreamStore.getState().start('c1', null, new AbortController());
    useStreamStore.getState().setStopping(true);
    useStreamStore
      .getState()
      .interrupt({ chatId: 'c1', live: emptyLiveTurn(), kind: 'stopped', message: null });
    useStreamStore.getState().finish();
    expect(useStreamStore.getState()).toMatchObject({
      chatId: null,
      live: null,
      pending: null,
      controller: null,
      stopping: false,
    });
    expect(useStreamStore.getState().interrupted).not.toBeNull();
  });

  it('dismissInterrupted removes the partial reply', () => {
    useStreamStore.setState({
      interrupted: { chatId: 'c1', live: emptyLiveTurn(), kind: 'stopped', message: null },
    });
    useStreamStore.getState().dismissInterrupted();
    expect(useStreamStore.getState().interrupted).toBeNull();
  });
});
