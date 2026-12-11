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

/** The same address with the settings page open at a part or the list (or closed, for null). */
export function searchWithSection(search: string, section: SettingsView | null): string {
  const params = new URLSearchParams(search);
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
