import { useQuery } from '@tanstack/react-query';
import { portalApi } from '../../api/filesystem';
import {
  Button,
  PHONE_QUERY,
  StatusLight,
  useMediaQuery,
  Window,
  WorkingDots,
} from '@archit342000/console-react';
import { Icon } from '../../components/icons/Icon';

/**
 * The browser window: the AI's own browser, shown live. It starts a session when it opens and says
 * whether it is starting, live or not running (with a way to try again).
 */
export function PortalDialog({ open, onClose }: { open: boolean; onClose: () => void }) {
  const session = useQuery({
    queryKey: ['portal'],
    queryFn: portalApi.init,
    enabled: open,
    staleTime: 0,
    gcTime: 0,
    retry: false,
  });
  const starting = session.isPending || session.isRefetching;
  const status = starting ? (
    <StatusLight label="Starting" busy />
  ) : session.isError ? (
    <StatusLight label="Not running" tone="bad" />
  ) : (
    <StatusLight label="Live" tone="ok" />
  );
  const phone = useMediaQuery(PHONE_QUERY);
  // The page the AI's browser is on, without the scheme, at the right of the light.
  const address = session.data?.url?.replace(/^https?:\/\//, '');
  return (
    <Window
      open={open}
      onClose={onClose}
      title="Browser window"
      maxWidth={680}
      hideClose={!phone}
      rule="solid"
      topBar={phone}
      footer={
        phone ? undefined : (
          <Button variant="ghost" onClick={onClose}>
            Close
          </Button>
        )
      }
    >
      <div className="tool-window">
        <div className="portal-status">
          {status}
          {address ? <span className="portal-address">{address}</span> : null}
        </div>
        {/* Only the live remote screen is a picture of another computer, dark day and night; the other states are the app's own. */}
        <div className={session.isSuccess ? 'portal-screen portal-screen--live' : 'portal-screen'}>
          {starting ? (
            <div className="portal-wait">
              <Icon name="globe" size={28} />
              <WorkingDots>Starting the browser</WorkingDots>
            </div>
          ) : session.isError ? (
            <div className="portal-fail" role="alert">
              <Icon name="globe" size={28} />
              <span>The browser did not start.</span>
              <span className="portal-fail__why">{session.error.message}</span>
              <Button variant="secondary" onClick={() => void session.refetch()}>
                Try again
              </Button>
            </div>
          ) : (
            <iframe
              title="Remote browser"
              className="portal-frame"
              src="/api/tools/portal/vnc/vnc.html?autoconnect=true&resize=scale&path=api/tools/portal/ws"
            />
          )}
        </div>
      </div>
    </Window>
  );
}
