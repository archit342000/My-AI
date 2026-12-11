import { createElement, type ReactNode } from 'react';
import { afterEach, describe, expect, it } from 'vitest';
import { act, renderHook } from '@testing-library/react';
import { MemoryRouter, useLocation } from 'react-router';
import { resetViewport, setPhone } from '../../test/viewport';
import {
  SETTINGS_LIST,
  SETTINGS_SECTIONS,
  parentProviderLevel,
  providerLevelFromSearch,
  searchWithProviderLevel,
  searchWithSection,
  viewFromSearch,
  useOpenSettings,
} from './settings-nav';

describe('SETTINGS_SECTIONS', () => {
  it('draws Signed-in devices with the device icon', () => {
    expect(SETTINGS_SECTIONS.find((s) => s.id === 'devices')?.icon).toBe('device');
  });
});

describe('viewFromSearch', () => {
  it('reads the list, a part, or nothing', () => {
    expect(viewFromSearch('?settings=list')).toBe(SETTINGS_LIST);
    expect(viewFromSearch('?settings=memory')).toBe('memory');
    expect(viewFromSearch('?settings=nonsense')).toBe('chat');
    expect(viewFromSearch('?other=1')).toBeNull();
  });

  it('writes the list into an address, keeping the rest', () => {
    expect(searchWithSection('?a=1', SETTINGS_LIST)).toBe('?a=1&settings=list');
    expect(searchWithSection('?a=1&settings=list', 'skills')).toBe('?a=1&settings=skills');
  });
});

describe('provider levels in the address', () => {
  it('reads a provider, its edit form and the new form; a form that does not fit is dropped', () => {
    expect(providerLevelFromSearch('?settings=providers')).toEqual({ provider: null, form: null });
    expect(providerLevelFromSearch('?settings=providers&provider=p1')).toEqual({
      provider: 'p1',
      form: null,
    });
    expect(providerLevelFromSearch('?provider=p1&form=edit')).toEqual({
      provider: 'p1',
      form: 'edit',
    });
    expect(providerLevelFromSearch('?form=edit')).toEqual({ provider: null, form: null });
    expect(providerLevelFromSearch('?provider=p1&form=new')).toEqual({
      provider: null,
      form: 'new',
    });
  });

  it('writes a level, keeping the rest of the address, and a change of part leaves the level', () => {
    expect(searchWithProviderLevel('?settings=providers', { provider: 'p1', form: 'edit' })).toBe(
      '?settings=providers&provider=p1&form=edit',
    );
    expect(
      searchWithProviderLevel('?a=1&settings=providers&provider=p1', {
        provider: null,
        form: null,
      }),
    ).toBe('?a=1&settings=providers');
    expect(searchWithSection('?settings=providers&provider=p1&form=edit', 'chat')).toBe(
      '?settings=chat',
    );
  });

  it('goes one level up: a form to its provider or the list, a provider to the list', () => {
    expect(parentProviderLevel({ provider: 'p1', form: 'edit' })).toEqual({
      provider: 'p1',
      form: null,
    });
    expect(parentProviderLevel({ provider: null, form: 'new' })).toEqual({
      provider: null,
      form: null,
    });
    expect(parentProviderLevel({ provider: 'p1', form: null })).toEqual({
      provider: null,
      form: null,
    });
    expect(parentProviderLevel({ provider: null, form: null })).toBeNull();
  });
});

describe('useOpenSettings', () => {
  afterEach(resetViewport);

  function open(section: Parameters<ReturnType<typeof useOpenSettings>>[0]) {
    const wrapper = ({ children }: { children: ReactNode }) =>
      createElement(MemoryRouter, { initialEntries: ['/chat/c1'] }, children);
    const { result } = renderHook(() => ({ open: useOpenSettings(), at: useLocation() }), {
      wrapper,
    });
    act(() => result.current.open(section));
    return result.current.at.search;
  }

  it('opens a part at that part, on a computer and on a phone', () => {
    setPhone(false);
    expect(open('skills')).toBe('?settings=skills');
    setPhone(true);
    expect(open('skills')).toBe('?settings=skills');
  });

  it('asks for the list: a phone gets the list, a computer gets Chat at the top', () => {
    setPhone(true);
    expect(open(SETTINGS_LIST)).toBe('?settings=list');
    setPhone(false);
    expect(open(SETTINGS_LIST)).toBe('?settings=chat');
  });
});
