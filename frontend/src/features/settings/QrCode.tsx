import { useMemo } from 'react';
import { qrPath } from '../../lib/qr';

/**
 * A QR code for `text`, drawn as one SVG path (no markup is injected). It is always dark on light,
 * in the night theme too: many scanners cannot read an inverted code. When the text is too long for a
 * code it says so instead of failing, and the caller keeps showing the text itself.
 */
export function QrCode({ text, label }: { text: string; label: string }) {
  const drawing = useMemo(() => {
    try {
      return { path: qrPath(text), error: null };
    } catch (err) {
      return {
        path: null,
        error: err instanceof Error ? err.message : 'The code could not be drawn.',
      };
    }
  }, [text]);

  if (!drawing.path) {
    return (
      <p className="qr__error" role="status">
        {drawing.error} Use the link below instead.
      </p>
    );
  }
  const { size, d } = drawing.path;
  return (
    <div className="qr">
      <svg
        className="qr__svg"
        viewBox={`0 0 ${size} ${size}`}
        role="img"
        aria-label={label}
        shapeRendering="crispEdges"
      >
        <path d={d} />
      </svg>
    </div>
  );
}
