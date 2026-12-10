import { PageTitle } from '../../app/PageTitle';
import { MessageList } from '../chat/MessageList';
import { toTurns } from '../../lib/chat-model';
import { useChatDetail } from '../chat/useChatQueries';
import { useUiStore } from '../../state/ui-store';
import { Greeting, OnSphere, useSphereDim } from '@archit342000/console-react';
import { useLocation } from 'react-router';
import { HeaderStatus } from '../../app/HeaderStatus';
import { useOnline } from '../../hooks/useOnline';
import { sectionFromSearch } from '../settings/settings-nav';

/** New-chat landing: the welcome hero and composer. A temporary chat is a page of its own: titled, and empty until the first message. */
export function HomePage() {
  const temporaryChatId = useUiStore((s) => s.temporaryChatId);
  const online = useOnline();
  const detail = useChatDetail(temporaryChatId ?? undefined);
  const turns = detail.data ? toTurns(detail.data.messages) : [];
  const showTranscript = temporaryChatId !== null;
  // The settings page lies over this page, so a screen with it open is a reading screen.
  const settingsOpen = sectionFromSearch(useLocation().search) !== null;
  // The greeting is an open screen: the sphere at full strength. A transcript is a reading screen.
  useSphereDim(showTranscript || settingsOpen ? 'read' : 'open');

  return (
    <>
      {showTranscript && temporaryChatId ? (
        <>
          <PageTitle>Temporary chat</PageTitle>
          <MessageList
            turns={turns}
            chatId={temporaryChatId}
            onChanged={() => void detail.refetch()}
          />
        </>
      ) : (
        <div id="messages">
          <div id="welcome-hero">
            <OnSphere className="greeting-area">
              <div className="greeting">
                <HeaderStatus />
                <Greeting>Hello there</Greeting>
                <p className="greeting-sub">
                  {online ? 'How can I help you today?' : 'Your chats are still here to read.'}
                </p>
              </div>
            </OnSphere>
          </div>
        </div>
      )}
    </>
  );
}
