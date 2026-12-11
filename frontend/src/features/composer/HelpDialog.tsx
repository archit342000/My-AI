import { Button, Modal, Row, Rows } from '@archit342000/console-react';
import type { SlashCommand } from './slash';

/**
 * What `/help` shows (the Tools menu has it too): a small pop-up, a sheet on a phone. The one line that
 * says how to use a command comes first, then each command in mono with what it does, in ruled rows.
 */
export function HelpDialog({
  open,
  onClose,
  commands,
}: {
  open: boolean;
  onClose: () => void;
  commands: readonly SlashCommand[];
}) {
  return (
    <Modal
      open={open}
      onClose={onClose}
      title="Commands and skills"
      hideClose
      grip
      maxWidth={520}
      footer={
        <Button variant="ghost" onClick={onClose}>
          Close
        </Button>
      }
    >
      <p className="help-list__note">
        Type a command in the message box and press Enter; a skill runs with its /name.
      </p>
      <Rows look="ruled" label="Commands and skills" className="help-rows">
        {commands.map((c) => (
          <Row
            key={c.name}
            start={<span className="help-list__command">{c.name}</span>}
            title={c.kind === 'skill' ? `Skill: ${c.description}` : c.description}
          />
        ))}
      </Rows>
    </Modal>
  );
}
