import { createContext } from 'react';
import type { IconName } from '../../components/icons/icon-paths';

/** One icon action a part puts in the phone's top bar (a provider's Edit provider). */
export interface PartHeadAction {
  icon: IconName;
  /** Its spoken name. */
  label: string;
  onPress: () => void;
  /** Off while the part cannot take the action (a provider that is busy). */
  disabled?: boolean;
}

/** What a part puts in the phone's top bar in place of its own name: its current screen's name and action. */
export interface PartHeadValue {
  title: string;
  action?: PartHeadAction;
}

export interface PartHeadContextValue {
  /** What the open part asked for, if anything (the settings frame reads it). */
  head: PartHeadValue | null;
  setHead: (head: PartHeadValue | null) => void;
}

/** Without a page (a part on its own, in a test) nothing is shown. */
export const PartHeadContext = createContext<PartHeadContextValue>({
  head: null,
  setHead: () => undefined,
});
