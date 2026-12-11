import { useContext } from 'react';
import { ChatMenuCtx } from './chat-menu-context';

/** What a row calls to open its menu (the provider owns the menu and every dialog it leads to). */
export function useOpenChatMenu() {
  return useContext(ChatMenuCtx);
}
