import { useLocation } from 'react-router';
import { Button, cx, IconButton, PHONE_QUERY, useMediaQuery } from '@archit342000/console-react';
import { Icon } from '../components/icons/Icon';
import { useChatHasNoFiles } from '../features/artifacts/useChatHasNoFiles';
import { useUiStore } from '../state/ui-store';

/**
 * Opens and closes the Files panel beside a chat: the words "Files" with the panel's icon on a
 * computer, the icon alone on a phone. Shown on pages with a message box; on the home page (no chat
 * yet) only a phone has it, switched off; and in the solid off look (still pressable) while the chat
 * has no files. Closing loses nothing: the panel saves what is unsaved as it goes away.
 */
export function FilesButton() {
  const path = useLocation().pathname;
  const phone = useMediaQuery(PHONE_QUERY);
  const toggleArtifacts = useUiStore((s) => s.toggleArtifacts);
  const artifactsOpen = useUiStore((s) => s.artifactsOpen);
  const noFiles = useChatHasNoFiles();
  const temporary = useUiStore((s) => s.temporaryChatId !== null);
  // While a chat loads there is nothing to show files of: the top bar is the title alone, as drawn.
  const loading = useUiStore((s) => s.chatLoading);

  if (path !== '/' && !path.startsWith('/chat/')) return null;
  if (path === '/' && !phone) return null;
  // A temporary chat has no files: its top bar is the title alone, as drawn.
  if (path === '/' && temporary) return null;
  if (loading && path.startsWith('/chat/')) return null;

  if (phone) {
    return (
      <IconButton
        id="nav-files-btn"
        icon="panel"
        label="Files"
        aria-pressed={artifactsOpen}
        className={cx(noFiles && 'top-right-btn--empty')}
        disabled={path === '/'}
        onClick={toggleArtifacts}
      />
    );
  }
  return (
    <Button
      id="nav-files-btn"
      variant="ghost"
      size="sm"
      aria-pressed={artifactsOpen}
      className={cx(noFiles && 'top-right-btn--empty')}
      onClick={toggleArtifacts}
    >
      <Icon name="panel" size={16} />
      Files
    </Button>
  );
}
