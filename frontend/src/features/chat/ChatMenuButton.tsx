import { useRef } from 'react';
import { IconButton } from '@archit342000/console-react';
import type { ChatSummary } from '../../api/types';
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
      label="More for this chat"
      aria-haspopup="menu"
      onClick={() => {
        const box = button.current?.getBoundingClientRect();
        if (!box) return;
        openMenu({ kind: 'chat', chat }, box.left, box.bottom + 4, button.current);
      }}
    />
  );
}
