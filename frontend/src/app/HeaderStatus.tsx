import { StatusLight } from '@archit342000/console-react';
import { useOnline } from '../hooks/useOnline';
import { useStreamStore } from '../state/stream-store';

/**
 * The status light in the app header: Ready, Thinking while a reply is being written, Stopping,
 * or Offline. On an open screen the header it sits in is on the sphere (`OnOpenSphere`).
 */
export function HeaderStatus() {
  const busy = useStreamStore((s) => s.chatId !== null);
  const stopping = useStreamStore((s) => s.stopping);
  const online = useOnline();

  const light = !online ? (
    <StatusLight label="Offline" tone="warn" />
  ) : stopping ? (
    <StatusLight label="Stopping" busy />
  ) : busy ? (
    <StatusLight label="Thinking" busy />
  ) : (
    <StatusLight label="Ready" tone="ok" />
  );
  return <div className="main-status">{light}</div>;
}
