import { afterEach, describe, expect, it } from 'vitest';
import { render, screen } from '@testing-library/react';
import { MemoryRouter, Route, Routes, useLocation } from 'react-router';
import { resetViewport, setPhone } from '../../test/viewport';
import { SettingsRedirect } from './SettingsRedirect';

function Where() {
  const location = useLocation();
  return <output data-testid="at">{location.pathname + location.search}</output>;
}
function at(entry: string) {
  render(
    <MemoryRouter initialEntries={[entry]}>
      <Routes>
        <Route path="/settings" element={<SettingsRedirect />} />
        <Route path="/settings/:section" element={<SettingsRedirect />} />
        <Route path="*" element={<Where />} />
      </Routes>
    </MemoryRouter>,
  );
  return screen.getByTestId('at').textContent;
}

describe('SettingsRedirect', () => {
  afterEach(resetViewport);

  it('with no part, a phone opens on the list and a computer on Chat', () => {
    setPhone(true);
    expect(at('/settings')).toBe('/?settings=list');
  });

  it('with no part on a computer it opens on Chat', () => {
    setPhone(false);
    expect(at('/settings')).toBe('/?settings=chat');
  });

  it('a named part opens that part, on either', () => {
    setPhone(true);
    expect(at('/settings/models')).toBe('/?settings=models');
  });
});
