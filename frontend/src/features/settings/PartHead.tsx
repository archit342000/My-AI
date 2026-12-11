import { useMemo, useState, type ReactNode } from 'react';
import { PartHeadContext, type PartHeadValue } from './PartHeadContext';

/** Holds what the open part asked the phone's top bar to show (a provider's name and Edit), for the frame. */
export function PartHead({ children }: { children: ReactNode }) {
  const [head, setHead] = useState<PartHeadValue | null>(null);
  const value = useMemo(() => ({ head, setHead }), [head]);
  return <PartHeadContext.Provider value={value}>{children}</PartHeadContext.Provider>;
}
