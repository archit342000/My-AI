import { useState } from 'react';
import { ApiError } from '../../../api/client';
import type { SignedInDevice } from '../../../api/devices';
import { Button } from '../../../components/ui/Button';
import { ConfirmDialog } from '../../../components/ui/ConfirmDialog';
import { EmptyState } from '../../../components/ui/EmptyState';
import { Notice } from '../../../components/ui/Notice';
import { SkeletonLines } from '../../../components/ui/Skeleton';
import { Tag } from '../../../components/ui/Tag';
import { showToast } from '../../../components/ui/toast-store';
import { fullDateTime } from '../../../lib/format-time';
import { SettingsSection } from '../forms';
import { useDevices, useRevokeDevice } from '../useDevices';

/** Signed-in devices: the phones signed in with the account. Sign one out so it stops syncing at once. */
export function DevicesSection() {
  const devices = useDevices();
  const revoke = useRevokeDevice();
  const [toRevoke, setToRevoke] = useState<SignedInDevice | null>(null);
  const list = devices.data ?? [];

  async function confirmRevoke() {
    const target = toRevoke;
    setToRevoke(null);
    if (!target) return;
    // mutateAsync, not the per-call callbacks of mutate: those only fire for the latest of overlapping revokes.
    try {
      await revoke.mutateAsync(target.id);
      showToast('Device signed out', 'success');
    } catch (err) {
      // A 403 is already toasted by the client, once.
      if (err instanceof ApiError && err.status === 403) return;
      if (err instanceof ApiError && err.status === 404)
        showToast('That device was already gone.', 'info');
      else
        showToast(
          err instanceof Error && err.message
            ? err.message
            : 'The device could not be signed out. Try again.',
          'error',
        );
    }
  }

  return (
    <SettingsSection
      id="devices"
      title="Signed-in devices"
      lead="Phones signed in with your account. Sign one out to stop it syncing at once."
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
            title="No signed-in devices"
            description="Sign in with your email in the My-AI app on your phone and it appears here."
          />
        ) : (
          <ul className="crud-list">
            {list.map((d) => (
              <li key={d.id} className="crud-row">
                <div className="crud-text">
                  <div className="crud-title">
                    <span className="crud-title__name">{d.name}</span>
                    {d.revoked_at ? <Tag>Signed out</Tag> : null}
                  </div>
                  <div className="ui-hint dev__sub">
                    Signed in {fullDateTime(d.created_at)}
                    {' · '}
                    {d.last_seen_at ? `Last used ${fullDateTime(d.last_seen_at)}` : 'Never used'}
                  </div>
                </div>
                {d.revoked_at ? null : (
                  <Button
                    variant="secondary"
                    size="sm"
                    aria-label={`Sign out ${d.name}`}
                    onClick={() => setToRevoke(d)}
                  >
                    Sign out
                  </Button>
                )}
              </li>
            ))}
          </ul>
        )}
      </div>
      <ConfirmDialog
        open={toRevoke !== null}
        title="Sign out this device?"
        message={`"${toRevoke?.name ?? ''}" is signed out at once and stops syncing. It can sign in again from the app.`}
        confirmLabel="Sign out"
        danger
        onCancel={() => setToRevoke(null)}
        onConfirm={() => void confirmRevoke()}
      />
    </SettingsSection>
  );
}
