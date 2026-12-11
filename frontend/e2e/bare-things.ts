import type { Page } from '@playwright/test';

// The check of rule book 3.3 as `docs/libraries.md` ("Things on the sphere", in the design repository)
// describes it: with the sphere running, no lit pixel of its canvas lies inside the box of any bare thing.
//
// A bare thing is a line of words, or a button, link, status light, small dotted drawing or marked shape
// (`data-sphere-shape`), that stands straight on the sphere: no panel, blur or fill of its own behind it.
// An `.on-sphere` block is not a panel: it is what makes the dots give way, so what is in it is sampled.

export interface BareThing {
  what: string;
  /** Viewport coordinates. */
  left: number;
  top: number;
  width: number;
  height: number;
  /** Inside an `.on-sphere` block, or marked `data-sphere-shape` (the sphere is told where it stands). */
  reported: boolean;
}

/** Every bare thing on the screen now, in viewport coordinates. */
export function bareThings(page: Page): Promise<BareThing[]> {
  return page.evaluate(() => {
    const surface = (el: Element) => {
      const style = getComputedStyle(el);
      const filter = style.backdropFilter || style.getPropertyValue('-webkit-backdrop-filter');
      if (filter && filter !== 'none') return true;
      if (style.backgroundImage !== 'none') return true;
      const alpha = /rgba?\(([^)]+)\)/.exec(style.backgroundColor)?.[1]?.split(/[,/ ]+/)[3];
      return style.backgroundColor !== 'transparent' && (alpha === undefined || Number(alpha) > 0);
    };
    const onPanel = (start: Element | null) => {
      for (let el = start; el && el !== document.body && el !== document.documentElement;) {
        if (surface(el)) return true;
        el = el.parentElement;
      }
      return false;
    };
    const drawn = (el: Element, box: DOMRect) => {
      const style = getComputedStyle(el);
      if (box.width <= 1 || box.height <= 1) return false;
      if (style.visibility === 'hidden' || Number(style.opacity) === 0) return false;
      if (box.right <= 0 || box.bottom <= 0) return false;
      if (box.left >= window.innerWidth || box.top >= window.innerHeight) return false;
      return !el.closest('script, style, [hidden], [aria-hidden="true"], .sphere');
    };
    const reported = (el: Element) => !!el.closest('.on-sphere, [data-sphere-shape]');
    const found: BareThing[] = [];
    const add = (what: string, box: DOMRect, el: Element) =>
      found.push({
        what,
        left: box.left,
        top: box.top,
        width: box.width,
        height: box.height,
        reported: reported(el),
      });

    // Lines of words.
    const range = document.createRange();
    const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    for (let node = walker.nextNode(); node; node = walker.nextNode()) {
      const text = node.textContent?.trim();
      const parent = node.parentElement;
      if (!text || !parent) continue;
      // The words of a button or link are measured with the button or link, as the library does.
      if (parent.closest('button, a')) continue;
      range.selectNodeContents(node);
      for (const rect of Array.from(range.getClientRects())) {
        if (!drawn(parent, rect) || onPanel(parent)) continue;
        add(`text "${text.slice(0, 30)}"`, rect, parent);
      }
    }
    // Shapes. A button or link that has a fill of its own is solid; a status light or drawing is always a shape.
    // Pictures and drawings that are not part of a button, link, light or dotted drawing are looked at too, so a
    // bare one that nobody marked `data-sphere-shape` fails the check instead of slipping past it.
    for (const el of Array.from(
      document.querySelectorAll('button, a, .led, .dotted-drawing, [data-sphere-shape], svg, img'),
    )) {
      if (
        el.matches('svg, img') &&
        el.closest('button, a, .led, .dotted-drawing, [data-sphere-shape]')
      )
        continue;
      const box = el.getBoundingClientRect();
      if (!drawn(el, box)) continue;
      const own = el.matches('button, a') && !el.matches('[data-sphere-shape]');
      if (own ? onPanel(el) : onPanel(el.parentElement)) continue;
      add(
        `${el.tagName.toLowerCase()}${el.className ? `.${String(el.className).split(' ')[0]}` : ''}`,
        box,
        el,
      );
    }
    return found;
  });
}

/** One look at the sphere's canvas: how many lit pixels lie in each box, and how many lie anywhere else. */
export interface Lit {
  /** The boxes with lit pixels in them: what, and how many. */
  inside: { what: string; lit: number; at: string }[];
  /** Lit pixels outside every box: proof that the sphere is drawing at all. */
  outside: number;
  /** A fingerprint of the whole canvas, to tell a moving sphere from a still one. */
  fingerprint: string;
}

/** The share of a dot's opacity under which it counts as unlit: a dot still giving way is under 0.05. */
export const LIT_ABOVE = 0.05;
/** A box is looked at this much smaller (at most a quarter of its shorter side), so an edge does not count. */
export const INSET = 4;

/** Counts lit pixels of `.sphere__dots` in the boxes of `things` (shrunk inward) and outside all of them. */
export function litPixels(page: Page, things: BareThing[]): Promise<Lit> {
  return page.evaluate(
    ({ things: boxes, litAbove, inset }) => {
      const canvas = document.querySelector('.sphere__dots') as HTMLCanvasElement | null;
      const ctx = canvas?.getContext('2d');
      if (!canvas || !ctx) throw new Error('The sphere has no canvas to look at');
      const scaleX = canvas.width / canvas.clientWidth;
      const scaleY = canvas.height / canvas.clientHeight;
      const { data, width, height } = ctx.getImageData(0, 0, canvas.width, canvas.height);
      const threshold = Math.round(litAbove * 255);
      const shrunk = boxes.map((box) => {
        const by = Math.min(inset, box.width / 4, box.height / 4);
        return {
          what: box.what,
          left: Math.max(0, Math.floor((box.left + by) * scaleX)),
          top: Math.max(0, Math.floor((box.top + by) * scaleY)),
          right: Math.min(width, Math.ceil((box.left + box.width - by) * scaleX)),
          bottom: Math.min(height, Math.ceil((box.top + box.height - by) * scaleY)),
        };
      });
      const lit = new Map<string, { count: number; at: string }>();
      let outside = 0;
      let hash = 5381;
      for (let y = 0; y < height; y++) {
        for (let x = 0; x < width; x++) {
          const alpha = data[(y * width + x) * 4 + 3] ?? 0;
          // A coarse fingerprint (every 7th pixel) is enough to tell a still canvas from a moving one.
          if ((x + y) % 7 === 0) hash = ((hash << 5) + hash + alpha) | 0;
          if (alpha <= threshold) continue;
          let inBox = false;
          for (const box of shrunk) {
            if (x >= box.left && x < box.right && y >= box.top && y < box.bottom) {
              const seen = lit.get(box.what);
              if (seen) seen.count++;
              else
                lit.set(box.what, {
                  count: 1,
                  at: `${x - box.left},${y - box.top} alpha ${alpha}`,
                });
              inBox = true;
            }
          }
          if (!inBox) outside++;
        }
      }
      return {
        inside: [...lit].map(([what, found]) => ({ what, lit: found.count, at: found.at })),
        outside,
        fingerprint: String(hash),
      };
    },
    { things, litAbove: LIT_ABOVE, inset: INSET },
  );
}
