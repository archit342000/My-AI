import type { ReactNode } from 'react';
import { OnSphere } from '@archit342000/console-react';
import { useScreenDim } from '../hooks/useScreenDim';

/**
 * Words and buttons in the header. On an open screen there is no panel behind them: they stand bare on
 * the sphere, so they are told to it and its dots give way (rule book 3.3). On a reading screen the
 * panel is behind them, and the dots are left alone.
 */
export function OnOpenSphere({ className, children }: { className: string; children: ReactNode }) {
  const open = useScreenDim() === 'open';
  return open ? (
    <OnSphere className={className}>{children}</OnSphere>
  ) : (
    <div className={className}>{children}</div>
  );
}
