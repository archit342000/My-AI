import { Navigate, useParams } from 'react-router';
import { PHONE_QUERY, useMediaQuery } from '@archit342000/console-react';
import { SETTINGS_LIST, SETTINGS_PARAM } from './settings-nav';

/**
 * `/settings` and `/settings/<part>` open the settings page over the home page. With no part, a phone
 * opens on the list of parts and a computer on Chat.
 */
export function SettingsRedirect() {
  const phone = useMediaQuery(PHONE_QUERY);
  const { section = phone ? SETTINGS_LIST : 'chat' } = useParams();
  return (
    <Navigate
      to={{ pathname: '/', search: `?${SETTINGS_PARAM}=${encodeURIComponent(section)}` }}
      replace
    />
  );
}
