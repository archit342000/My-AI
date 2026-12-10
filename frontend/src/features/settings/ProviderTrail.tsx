import { Crumbs } from '@archit342000/console-react';
import { useLocation } from 'react-router';
import { searchWithSection } from './settings-nav';

/**
 * The trail at the top of the Providers part while a provider, New provider or Edit provider is open on a
 * computer (rule book 7.6). The first crumb is a real address (a modified click opens it as it is: the list); a plain
 * click goes up one level instead, through `onUp`.
 */
export function ProviderTrail({ steps, onUp }: { steps: string[]; onUp: () => void }) {
  const location = useLocation();
  const trail = [
    { label: 'Providers', href: searchWithSection(location.search, 'providers') },
    ...steps.map((label) => ({ label })),
  ];
  return (
    <div
      className="prov-trail"
      onClick={(event) => {
        // A modified click (a new tab, a new window) keeps the link's own address.
        if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
        if ((event.target as HTMLElement).closest('a')) {
          event.preventDefault();
          onUp();
        }
      }}
    >
      <Crumbs trail={trail} />
    </div>
  );
}
