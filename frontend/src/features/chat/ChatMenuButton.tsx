import { useRef } from 'react';
import { IconButton } from '@archit342000/console-react';
import type { ChatSummary } from '../../api/types';
import { CHAT_MENU_WIDTH } from '../sidebar/ChatMenuProvider';
import { useOpenChatMenu } from '../sidebar/useOpenChatMenu';

/**
 * The chat's menu from the header (rule book 14.7): the same menu as the list's, because both open
 * the one `ChatMenuProvider`. Rename comes first, Delete last, in red, and it asks first.
 */
export function ChatMenuButton({ chat }: { chat: ChatSummary }) {
  const openMenu = useOpenChatMenu();
  const button = useRef<HTMLButtonElement>(null);
  return (
    <IconButton
      ref={button}
      icon="more"
      // The menu it opens is the label; a tooltip would sit over that menu.
      tooltip={false}
      label="More for this chat"
      aria-haspopup="menu"
      onClick={() => {
        const box = button.current?.getBoundingClientRect();
        if (!box) return;
        // The menu's right edge sits under the button, as drawn (it is the menu's minimum width wide).
        const x = Math.max(8, box.right - CHAT_MENU_WIDTH);
        openMenu({ kind: 'chat', chat }, x, box.bottom + 4, button.current);
      }}
    />
  );
}
