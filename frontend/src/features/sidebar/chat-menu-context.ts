import { createContext } from 'react';
import type { ChatSummary, Workspace } from '../../api/types';

export type Target =
  { kind: 'chat'; chat: ChatSummary } | { kind: 'workspace'; workspace: Workspace };

/** Opens the menu for a row at a point; `from` is the row, which later anchors the rename pop-up. */
export const ChatMenuCtx = createContext<
  (t: Target, x: number, y: number, from: HTMLElement | null) => void
>(() => undefined);
