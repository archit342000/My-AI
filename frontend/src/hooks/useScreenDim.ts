import { useEffect, useState } from 'react';

/** What the screen on show has said about the sphere with `useSphereDim`: "open" or "read" (the default). */
function readDim(): 'open' | 'read' {
  return document.documentElement.dataset.dim === 'open' ? 'open' : 'read';
}

/**
 * Whether the screen on show is an open one, with no panel behind the header (`data-dim` on <html>, the
 * same word the sheets read to take the panel away). On an open screen the header's words and buttons
 * stand bare on the sphere (rule book 3.3).
 */
export function useScreenDim(): 'open' | 'read' {
  const [dim, setDim] = useState(readDim);
  useEffect(() => {
    const root = document.documentElement;
    const watch = new MutationObserver(() => setDim(readDim()));
    watch.observe(root, { attributes: true, attributeFilter: ['data-dim'] });
    // The observer hears a word said later (a page's own effect runs after this one); this read covers one said before.
    setDim(readDim());
    return () => watch.disconnect();
  }, []);
  return dim;
}
