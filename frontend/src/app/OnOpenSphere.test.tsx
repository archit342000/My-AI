import { act, render } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';
import { OnOpenSphere } from './OnOpenSphere';
import { HeaderStatus } from './HeaderStatus';

describe('OnOpenSphere', () => {
  afterEach(() => document.documentElement.removeAttribute('data-dim'));

  it('on an open screen the header words stand on the sphere, where the dots give way to them', () => {
    document.documentElement.dataset.dim = 'open';
    const { container } = render(
      <OnOpenSphere className="main-head__right">
        <HeaderStatus />
      </OnOpenSphere>,
    );
    expect(container.querySelector('.on-sphere.main-head__right .led')).not.toBeNull();
    expect(container.querySelector('.fade-layer')).toBeNull();
  });

  it('on a reading screen the panel is behind them and the sphere is not told about them', () => {
    const { container } = render(
      <OnOpenSphere className="main-head__right">
        <HeaderStatus />
      </OnOpenSphere>,
    );
    expect(container.querySelector('.on-sphere')).toBeNull();
    expect(container.querySelector('.main-head__right .led')).not.toBeNull();
  });

  it('follows the screen when it turns open', async () => {
    const { container } = render(
      <OnOpenSphere className="main-head__right">
        <HeaderStatus />
      </OnOpenSphere>,
    );
    expect(container.querySelector('.on-sphere')).toBeNull();
    await act(async () => {
      document.documentElement.dataset.dim = 'open';
      await Promise.resolve();
    });
    expect(container.querySelector('.on-sphere')).not.toBeNull();
  });
});
