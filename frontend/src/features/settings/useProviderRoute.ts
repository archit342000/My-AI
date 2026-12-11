import { useCallback, useMemo } from 'react';
import { useLocation, useNavigate } from 'react-router';
import {
  parentProviderLevel,
  providerLevelFromSearch,
  searchWithProviderLevel,
  type ProviderLevel,
} from './settings-nav';
import { useLeaveGuard } from './useLeaveGuard';

/** What a history step that opened a provider level carries, so "up" can go back over it. */
type Stepped = { providerStep?: boolean } | null;

export interface ProviderRoute {
  level: ProviderLevel;
  open: (providerId: string) => void;
  openNew: () => void;
  openEdit: (providerId: string) => void;
  /** One level up (a form to its provider, a provider to the list). Does nothing on the list. */
  up: () => void;
}

/**
 * The one place that moves inside the Providers part. A phone adds a history step for each level, so
 * Back returns one level; a computer replaces the address (keeping its state, so Back out of Settings
 * still goes over the step that opened the page).
 */
export function useProviderRoute(): ProviderRoute {
  const location = useLocation();
  const navigate = useNavigate();
  const { phone } = useLeaveGuard();
  const level = useMemo(() => providerLevelFromSearch(location.search), [location.search]);
  const stepped = (location.state as Stepped)?.providerStep === true;

  const to = useCallback(
    (next: ProviderLevel) => ({
      pathname: location.pathname,
      search: searchWithProviderLevel(location.search, next),
    }),
    [location.pathname, location.search],
  );
  const move = useCallback(
    (next: ProviderLevel) => {
      if (phone)
        navigate(to(next), { state: { ...(location.state as object | null), providerStep: true } });
      else navigate(to(next), { replace: true, state: location.state });
    },
    [phone, navigate, to, location.state],
  );

  const up = useCallback(() => {
    const parent = parentProviderLevel(level);
    if (!parent) return;
    if (phone && stepped) navigate(-1);
    else navigate(to(parent), { replace: true, state: location.state });
  }, [level, phone, stepped, navigate, to, location.state]);

  return useMemo(
    () => ({
      level,
      open: (provider) => move({ provider, form: null }),
      openNew: () => move({ provider: null, form: 'new' }),
      openEdit: (provider) => move({ provider, form: 'edit' }),
      up,
    }),
    [level, move, up],
  );
}
