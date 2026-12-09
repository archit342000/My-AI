import { useState } from 'react';
import { ApiError } from '../../../api/client';
import type { PairedDevice } from '../../../api/devices';
import { Button } from '../../../components/ui/Button';
import { ConfirmDialog } from '../../../components/ui/ConfirmDialog';
import { EmptyState } from '../../../components/ui/EmptyState';
import { Notice } from '../../../components/ui/Notice';
import { SkeletonLines } from '../../../components/ui/Skeleton';
import { Tag } from '../../../components/ui/Tag';
import { showToast } from '../../../components/ui/toast-store';
import { fullDateTime } from '../../../lib/format-time';
import { SettingsSection } from '../forms';
import { PairDeviceDialog } from '../PairDeviceDialog';
import { useDevices, useRevokeDevice } from '../useDevices';

/** Devices: the phones paired with the account. Pair a new one, or revoke one so its token stops working at once. */
export function DevicesSection() {
  const devices = useDevices();
  const revoke = useRevokeDevice();
  const [pairing, setPairing] = useState(false);
  const [toRevoke, setToRevoke] = useState<PairedDevice | null>(null);
  const list = devices.data ?? [];
  const pairButton = (
    <Button variant="quiet" onClick={() => setPairing(true)}>
      Pair a device
    </Button>
  );

  // The empty state carries its own button.
  const showPairButton = devices.isError || list.length > 0;

  async function confirmRevoke() {
    const target = toRevoke;
    setToRevoke(null);
    if (!target) return;
    // mutateAsync, not the per-call callbacks of mutate: those only fire for the latest of overlapping revokes.
    try {
      await revoke.mutateAsync(target.id);
      showToast('Device revoked', 'success');
    } catch (err) {
      // A 403 is already toasted by the client, once.
      if (err instanceof ApiError && err.status === 403) return;
      if (err instanceof ApiError && err.status === 404)
        showToast('That device was already gone.', 'info');
      else
        showToast(
          err instanceof Error && err.message
            ? err.message
            : 'The device could not be revoked. Try again.',
          'error',
        );
    }
  }

  return (
    <SettingsSection
      id="devices"
      title="Devices"
      lead="Phones paired with your account. Revoke one to stop it working at once."
    >
      <div className="dev">
        {devices.isPending ? (
          <SkeletonLines widths={['70%', '45%']} />
        ) : devices.isError && devices.data === undefined ? (
          <Notice tone="bad" actionLabel="Try again" onAction={() => void devices.refetch()}>
            The devices could not be loaded. {devices.error.message}
          </Notice>
        ) : list.length === 0 ? (
          <EmptyState
            title="No devices paired"
            description="Pair a phone to use your chats on it."
            action={pairButton}
          />
        ) : (
          <ul className="crud-list">
            {list.map((d) => (
              <li key={d.id} className="crud-row">
                <div className="crud-text">
                  <div className="crud-title">
                    <span className="crud-title__name">{d.name}</span>
                    {d.revoked_at ? <Tag>Revoked</Tag> : null}
                  </div>
                  <div className="ui-hint dev__sub">
                    {d.via === 'signin' ? 'Added by sign-in' : 'Paired'} {fullDateTime(d.created_at)}
                    {' · '}
                    {d.last_seen_at ? `Last used ${fullDateTime(d.last_seen_at)}` : 'Never used'}
                  </div>
                </div>
                {d.revoked_at ? null : (
                  <Button
                    variant="secondary"
                    size="sm"
                    aria-label={`Revoke ${d.name}`}
                    onClick={() => setToRevoke(d)}
                  >
                    Revoke
                  </Button>
                )}
              </li>
            ))}
          </ul>
        )}
        {showPairButton ? pairButton : null}
      </div>
      {/* Mounted here, outside the branches above, so a list that goes from empty to one row cannot drop a shown secret. */}
      <PairDeviceDialog open={pairing} onClose={() => setPairing(false)} />
      <ConfirmDialog
        open={toRevoke !== null}
        title="Revoke this device?"
        message={`"${toRevoke?.name ?? ''}" stops working at once. You can pair it again later.`}
        confirmLabel="Revoke device"
        danger
        onCancel={() => setToRevoke(null)}
        onConfirm={() => void confirmRevoke()}
      />
    </SettingsSection>
  );
}
