import { describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, within } from '@testing-library/react';
import { ActionRow, SettingRow, SettingsGroup, SubHead, ToggleRow } from './forms';

describe('settings rows', () => {
  it('a group is one named list, and each setting is one of its items', () => {
    render(
      <SettingsGroup label="Sampling">
        <SettingRow label="Temperature" hint="Lower is steadier.">
          {({ id }) => <input id={id} />}
        </SettingRow>
        <ToggleRow checked onChange={() => undefined} label="Vision input" />
      </SettingsGroup>,
    );
    const list = screen.getByRole('list', { name: 'Sampling' });
    expect(within(list).getAllByRole('listitem')).toHaveLength(2);
  });

  it('a setting names its control and describes it by the hint', () => {
    render(
      <SettingsGroup label="Sampling">
        <SettingRow label="Temperature" hint="Lower is steadier.">
          {({ id, hintId }) => <input id={id} aria-describedby={hintId} />}
        </SettingRow>
      </SettingsGroup>,
    );
    const box = screen.getByLabelText('Temperature');
    expect(box).toHaveAccessibleDescription('Lower is steadier.');
  });

  it('a wide setting says so, so its control can drop under the words on a phone', () => {
    render(
      <SettingsGroup label="g">
        <SettingRow label="Model" wide>
          {({ id }) => <input id={id} />}
        </SettingRow>
      </SettingsGroup>,
    );
    expect(screen.getByRole('listitem')).toHaveClass('set-row--wide');
  });

  it('a toggle row is one switch that reports its change', () => {
    const onChange = vi.fn();
    render(
      <SettingsGroup label="g">
        <ToggleRow
          checked={false}
          onChange={onChange}
          label="Vision input"
          description="Pictures."
        />
      </SettingsGroup>,
    );
    fireEvent.click(screen.getByRole('switch', { name: 'Vision input' }));
    expect(onChange).toHaveBeenCalledWith(true);
  });

  it('an action row names the thing and leaves the button to name itself', () => {
    render(
      <SettingsGroup label="Danger zone">
        <ActionRow title="Delete all chats" hint="This cannot be undone.">
          <button>Delete all</button>
        </ActionRow>
      </SettingsGroup>,
    );
    expect(screen.getByRole('button', { name: 'Delete all' })).toBeTruthy();
    expect(screen.getByText('This cannot be undone.')).toBeTruthy();
  });
});

describe('SubHead', () => {
  it('is a label and its tick rule by default', () => {
    const { container } = render(<SubHead>Sampling</SubHead>);
    expect(screen.getByRole('heading', { level: 3, name: 'Sampling' })).toBeTruthy();
    expect(container.querySelector('.ticks')).not.toBeNull();
  });

  it('with a figure or note at the right it has no rule, and rule={false} drops the rule', () => {
    const { container } = render(
      <>
        <SubHead end="2 of 4 on">Models</SubHead>
        <SubHead rule={false}>Plain</SubHead>
      </>,
    );
    expect(screen.getByText('2 of 4 on')).toBeTruthy();
    expect(container.querySelector('.ticks')).toBeNull();
  });
});
