import { createContext } from 'react';

/** A screen of its own inside a part on a phone (Edit persona, Speed test): its name and the way back. */
export interface SubScreen {
  title: string;
  onBack: () => void;
}

export interface SubScreenRegistry {
  /** Shows a sub-screen in the top bar; null takes it away. */
  register: (screen: SubScreen | null) => void;
}

/** Without a settings frame around (a list on its own in a test) nothing is registered. */
export const SubScreenContext = createContext<SubScreenRegistry>({ register: () => undefined });
