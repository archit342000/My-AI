import { useEffect, useRef, useState } from 'react';
import { ApiError } from '../../../api/client';
import type { SignedInDevice } from '../../../api/devices';
import {
  Button,
  ConfirmRow,
  EmptyState,
  Notice,
  Row,
  Rows,
  showToast,
  SkeletonLines,
  Tag,
  useToastStore,
} from '@archit342000/console-react';
import { Icon } from '../../../components/icons/Icon';
import { whenLabel } from '../../../lib/format-time';
import { SettingsSection } from '../forms';
import { useDevices, useRevokeDevice } from '../useDevices';

const LEAD = 'Phones signed in with your account. Sign one out to stop it syncing at once.';

/** Signed-in devices: the phones signed in with the account. Sign one out so it stops syncing at once. */
export function DevicesSection() {
  const devices = useDevices();
  const revoke = useRevokeDevice();
  // The id of the device whose row is asking. Only one row asks at a time.
  const [asking, setAsking] = useState<string | null>(null);
  const signOutButtons = useRef(new Map<string, HTMLButtonElement | null>());
  const focusAfterKeep = useRef<string | null>(null);
  const list = devices.data ?? [];
  // Loaded and nothing in it: the empty state stands alone, without the lead line above it.
  const emptyList = devices.data !== undefined && list.length === 0;
  // A device that is gone, or already signed out by another session, is not asked about.
  const asked = list.find((d) => d.id === asking && !d.revoked_at);

  // After Keep or a failed sign-out the row is drawn again, so its Sign out button gets the focus back.
  useEffect(() => {
    if (asked || focusAfterKeep.current === null) return;
    signOutButtons.current.get(focusAfterKeep.current)?.focus();
    focusAfterKeep.current = null;
  }, [asked]);

  function keep(device: SignedInDevice) {
    focusAfterKeep.current = device.id;
    setAsking(null);
  }

  async function signOut(device: SignedInDevice) {
    try {
      await revoke.mutateAsync(device.id);
      // Drawn without a close cross: it is a brief message that leaves by itself.
      useToastStore
        .getState()
        .show('Device signed out', 'success', undefined, { dismissible: false });
    } catch (err) {
      // The row comes back as it was, so its Sign out button gets the focus.
      focusAfterKeep.current = device.id;
      // A 403 is already toasted by the client, once; a 401 raises the session-expired banner.
      if (err instanceof ApiError && (err.status === 403 || err.status === 401)) return;
      if (err instanceof ApiError && err.status === 404)
        showToast('That device was already gone.', 'info');
      else showToast("Couldn't sign the device out. Try again.", 'error');
    } finally {
      setAsking(null);
    }
  }

  return (
    <SettingsSection
      id="devices"
      title="Signed-in devices"
      lead={emptyList ? undefined : LEAD}
      leadOnPhone
    >
      <div className={emptyList ? 'dev dev--empty' : 'dev'}>
        {devices.isPending ? (
          <SkeletonLines widths={['70%', '45%']} />
        ) : devices.isError && devices.data === undefined ? (
          <Notice tone="bad" actionLabel="Try again" onAction={() => void devices.refetch()}>
            The devices could not be loaded. {devices.error.message}
          </Notice>
        ) : list.length === 0 ? (
          <EmptyState
            title="No signed-in devices"
            description="Sign in with your email in the My AI app on your phone and it appears here."
          />
        ) : (
          <>
            <Rows look="boxed" label="Signed-in devices" className="crud-rows">
              {list.map((d) =>
                asked?.id === d.id ? (
                  <ConfirmRow
                    key={d.id}
                    question={`Sign out ${d.name}? It stops syncing at once.`}
                    confirmLabel="Sign out"
                    keepLabel="Keep"
                    busy={revoke.isPending}
                    onConfirm={() => void signOut(d)}
                    onKeep={() => keep(d)}
                  />
                ) : (
                  <Row
                    key={d.id}
                    className={d.revoked_at ? 'dev-row dev-row--out' : 'dev-row'}
                    start={<Icon name="device" size={18} />}
                    title={d.name}
                    sub={`Signed in ${whenLabel(d.created_at)} · ${
                      d.last_seen_at ? `Last used ${whenLabel(d.last_seen_at)}` : 'Never used'
                    }`}
                    end={
                      d.revoked_at ? (
                        <Tag>Signed out</Tag>
                      ) : (
                        <Button
                          ref={(el) => {
                            if (el) signOutButtons.current.set(d.id, el);
                            else signOutButtons.current.delete(d.id);
                          }}
                          variant="secondary"
                          size="sm"
                          aria-label={`Sign out ${d.name}`}
                          disabled={revoke.isPending}
                          reason="A sign-out is running."
                          onClick={() => setAsking(d.id)}
                        >
                          Sign out
                        </Button>
                      )
                    }
                  />
                ),
              )}
            </Rows>
            <p className="ui-hint dev__note">
              To add a phone, sign in with your email in the My AI app on it.
            </p>
          </>
        )}
      </div>
    </SettingsSection>
  );
}
