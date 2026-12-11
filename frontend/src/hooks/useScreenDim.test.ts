import { act, renderHook } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';
import { useScreenDim } from './useScreenDim';

describe('useScreenDim', () => {
  afterEach(() => document.documentElement.removeAttribute('data-dim'));

  it('is a reading screen until a screen says it is open, and follows it back', async () => {
    const { result } = renderHook(() => useScreenDim());
    expect(result.current).toBe('read');
    await act(async () => {
      document.documentElement.dataset.dim = 'open';
      await Promise.resolve();
    });
    expect(result.current).toBe('open');
    await act(async () => {
      document.documentElement.dataset.dim = 'read';
      await Promise.resolve();
    });
    expect(result.current).toBe('read');
  });

  it('knows a word that was said before it was first used', () => {
    document.documentElement.dataset.dim = 'open';
    const { result } = renderHook(() => useScreenDim());
    expect(result.current).toBe('open');
  });
});
