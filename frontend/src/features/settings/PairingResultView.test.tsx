import { createRef } from 'react';
import { describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import type { PairingResult } from '../../api/devices';
import { PairingResultView } from './PairingResultView';

const result: PairingResult = {
  v: 1,
  base_url: 'https://my-ai.example.com',
  access: { client_id: 'abc.access', client_secret: 'cf-secret' },
  device: { id: 'd1', token: 'mai_dev_TOKEN' },
  name: 'Pixel 9',
  link: 'myai://pair?p=abc',
};

describe('PairingResultView', () => {
  it('shows the link on its own and the payload without it, with the heading ready for focus', () => {
    const heading = createRef<HTMLHeadingElement>();
    render(
      <PairingResultView result={result} heading={heading} link={createRef()} onCopy={() => {}} />,
    );
    expect(screen.getByText('myai://pair?p=abc')).toBeTruthy();
    const payload = JSON.parse(document.querySelector('pre')?.textContent ?? '{}') as Record<
      string,
      unknown
    >;
    expect(Object.keys(payload).sort()).toEqual(['access', 'base_url', 'device', 'name', 'v']);
    expect(heading.current?.textContent).toBe('Scan this with the phone');
    expect(heading.current?.tabIndex).toBe(-1);
  });

  it('Copy link calls back', () => {
    const onCopy = vi.fn();
    render(
      <PairingResultView
        result={result}
        heading={createRef()}
        link={createRef()}
        onCopy={onCopy}
      />,
    );
    fireEvent.click(screen.getByRole('button', { name: 'Copy link' }));
    expect(onCopy).toHaveBeenCalledTimes(1);
  });
});
