import { Button, Modal, Row, Rows } from '@archit342000/console-react';
import { Icon } from '../../components/icons/Icon';
import type { Workspace } from '../../api/types';
import { workspaceIconName } from '../../lib/workspace-icon';

/**
 * "Move to a workspace": the chat menu's row is a plain row (no submenu arrow, and the phone's sheet has
 * no submenus), so the choice of workspace is made here: one row per workspace, and one to take the chat
 * out of its workspace when it is in one.
 */
export function MoveDialog({
  open,
  workspaces,
  inWorkspace,
  onPick,
  onCancel,
}: {
  open: boolean;
  /** The workspaces the chat can go to (not the one it is in). */
  workspaces: readonly Workspace[];
  inWorkspace: boolean;
  /** `null` takes the chat out of its workspace. */
  onPick: (workspaceId: string | null) => void;
  onCancel: () => void;
}) {
  return (
    <Modal
      open={open}
      onClose={onCancel}
      title="Move to a workspace"
      maxWidth={400}
      footer={
        <Button variant="ghost" onClick={onCancel}>
          Cancel
        </Button>
      }
    >
      <Rows look="ruled" label="Workspaces">
        {workspaces.map((w) => (
          <Row
            key={w.id}
            start={<Icon name={workspaceIconName(w.icon)} size={18} />}
            title={w.name}
            onPress={() => onPick(w.id)}
          />
        ))}
        {inWorkspace ? (
          <Row
            key="none"
            start={<Icon name="close" size={18} />}
            title="Remove from workspace"
            onPress={() => onPick(null)}
          />
        ) : null}
      </Rows>
    </Modal>
  );
}
