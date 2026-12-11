import { useCallback } from 'react';
import { useLocation, useNavigate } from 'react-router';
import { PHONE_QUERY, useMediaQuery } from '@archit342000/console-react';
import type { IconName } from '../../components/icons/icon-paths';

/** The parts of the settings page, in the order they are listed. */
export const SETTINGS_SECTIONS = [
  { id: 'chat', label: 'Chat', icon: 'message-square', admin: false },
  { id: 'models', label: 'Models', icon: 'chip', admin: true },
  { id: 'providers', label: 'Providers', icon: 'list', admin: true },
  { id: 'personas', label: 'Personas', icon: 'user', admin: false },
  { id: 'skills', label: 'Skills', icon: 'zap', admin: false },
  { id: 'memory', label: 'Memory', icon: 'bookmark', admin: false },
  { id: 'devices', label: 'Signed-in devices', icon: 'device', admin: false },
  { id: 'agents', label: 'Agents', icon: 'nodes', admin: true },
  { id: 'system', label: 'System', icon: 'sliders', admin: false },
] as const satisfies ReadonlyArray<{ id: string; label: string; icon: IconName; admin: boolean }>;

export type SettingsSectionId = (typeof SETTINGS_SECTIONS)[number]['id'];

/** The address value for the list of parts (what a phone opens on). */
export const SETTINGS_LIST = 'list';

/** What the settings page can show: one of its parts, or the list of parts. */
export type SettingsView = SettingsSectionId | typeof SETTINGS_LIST;

/** The name of the address-bar value that says the settings page is open, and at which part. */
export const SETTINGS_PARAM = 'settings';

/** The section a search string asks for, or null when the settings page is not open. */
export function sectionFromSearch(search: string): SettingsSectionId | null {
  const value = new URLSearchParams(search).get(SETTINGS_PARAM);
  if (value === null) return null;
  return SETTINGS_SECTIONS.find((s) => s.id === value)?.id ?? 'chat';
}

/** The view a search string asks for: the list of parts, a part, or null when the page is not open. */
export function viewFromSearch(search: string): SettingsView | null {
  const value = new URLSearchParams(search).get(SETTINGS_PARAM);
  if (value === null) return null;
  return value === SETTINGS_LIST ? SETTINGS_LIST : sectionFromSearch(search);
}

/** The address values that say which provider the Providers part has opened, and which form. */
export const PROVIDER_PARAM = 'provider';
export const FORM_PARAM = 'form';

/**
 * Where the Providers part is: the list (nothing set), one provider's page (`provider`), its edit form
 * (`provider` and `form=edit`) or the new-provider form (`form=new`).
 */
export interface ProviderLevel {
  provider: string | null;
  form: 'new' | 'edit' | null;
}

/** The level an address asks for; a form that does not fit (an edit with no provider) is dropped. */
export function providerLevelFromSearch(search: string): ProviderLevel {
  const params = new URLSearchParams(search);
  const provider = params.get(PROVIDER_PARAM) || null;
  const form = params.get(FORM_PARAM);
  if (form === 'new') return { provider: null, form: 'new' };
  if (form === 'edit' && provider) return { provider, form: 'edit' };
  return { provider, form: null };
}

/** The same address at another level of the Providers part. */
export function searchWithProviderLevel(search: string, level: ProviderLevel): string {
  const params = new URLSearchParams(search);
  params.delete(PROVIDER_PARAM);
  params.delete(FORM_PARAM);
  if (level.provider) params.set(PROVIDER_PARAM, level.provider);
  if (level.form) params.set(FORM_PARAM, level.form);
  const text = params.toString();
  return text ? `?${text}` : '';
}

/** The level one step up (a form to its provider or the list, a provider to the list); null on the list. */
export function parentProviderLevel(level: ProviderLevel): ProviderLevel | null {
  if (level.form === 'edit') return { provider: level.provider, form: null };
  if (level.form === 'new' || level.provider) return { provider: null, form: null };
  return null;
}

/** The same address with the settings page open at a part or the list (or closed, for null). */
export function searchWithSection(search: string, section: SettingsView | null): string {
  const params = new URLSearchParams(search);
  // Another part, or none, is never inside a provider.
  params.delete(PROVIDER_PARAM);
  params.delete(FORM_PARAM);
  if (section === null) params.delete(SETTINGS_PARAM);
  else params.set(SETTINGS_PARAM, section);
  const text = params.toString();
  return text ? `?${text}` : '';
}

/**
 * Opens the settings page over the page that is on screen. That page stays as it is underneath (a
 * chat keeps its own settings and an answer keeps arriving), and Back returns to it.
 */
export function useOpenSettings(): (section: SettingsView) => void {
  const navigate = useNavigate();
  const location = useLocation();
  const phone = useMediaQuery(PHONE_QUERY);
  return useCallback(
    (section) => {
      const open = sectionFromSearch(location.search) !== null;
      // Only a phone has a list of parts to open on; a computer shows Chat at the top.
      const view = section === SETTINGS_LIST && !phone ? 'chat' : section;
      navigate(
        { pathname: location.pathname, search: searchWithSection(location.search, view) },
        // Opening adds a step to go back over; moving between parts does not.
        { replace: open, state: { ...(location.state as object | null), settingsOpened: true } },
      );
    },
    [navigate, location, phone],
  );
}
