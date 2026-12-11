import { Icon } from '../../components/icons/Icon';
import { Rows, Row } from '@archit342000/console-react';
import type { SETTINGS_SECTIONS, SettingsSectionId } from './settings-nav';

/** The phone's first screen: one row for each part, each opening that part as a screen of its own. */
export function SettingsPartsList({
  sections,
  onOpen,
}: {
  sections: ReadonlyArray<(typeof SETTINGS_SECTIONS)[number]>;
  onOpen: (id: SettingsSectionId) => void;
}) {
  return (
    <Rows look="ruled" label="Settings sections">
      {sections.map((s) => (
        <Row
          key={s.id}
          title={s.label}
          end={<Icon name="chevron-right" size={16} />}
          onPress={() => onOpen(s.id)}
        />
      ))}
    </Rows>
  );
}
