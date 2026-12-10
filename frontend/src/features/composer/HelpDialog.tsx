import { Row, Rows, Window } from '@archit342000/console-react';
import type { SlashCommand } from './slash';

/** What `/help` shows: the built-in commands and the user's skills, each with its description. */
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
    <Window open={open} onClose={onClose} title="Commands and skills" maxWidth={560}>
      <Rows look="ruled" label="Commands and skills" className="help-list">
        {commands.map((c) => (
          <Row key={c.name} className="help-list__row" title={c.name} sub={c.description} />
        ))}
      </Rows>
      <p className="help-list__note">
        Type a command in the message box and press Enter; a skill runs with its /name.
      </p>
    </Window>
  );
}
