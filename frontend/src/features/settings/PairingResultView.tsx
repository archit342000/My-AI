import type { RefObject } from 'react';
import type { PairingResult } from '../../api/devices';
import { Button } from '../../components/ui/Button';
import { Notice } from '../../components/ui/Notice';
import { QrCode } from './QrCode';

/** What the pairing dialog shows once the server has answered: the QR code, the link and the payload. */
export function PairingResultView({
  result,
  heading,
  link,
  onCopy,
}: {
  result: PairingResult;
  heading: RefObject<HTMLHeadingElement | null>;
  link: RefObject<HTMLElement | null>;
  onCopy: () => void;
}) {
  const { link: pairingLink, ...payload } = result;
  return (
    <>
      <Notice tone="warn">
        This is shown once and holds secrets. Pair the phone now: when you close this, it is gone.
      </Notice>
      <h3 ref={heading} tabIndex={-1} className="pair__heading">
        Scan this with the phone
      </h3>
      <QrCode text={pairingLink} label={`QR code to pair ${result.name}`} />
      <div className="pair__row">
        <code ref={link} className="pair__link">
          {pairingLink}
        </code>
        <Button variant="secondary" size="sm" onClick={onCopy}>
          Copy link
        </Button>
      </div>
      <h3 className="pair__heading">Payload</h3>
      <pre className="pair__payload">{JSON.stringify(payload, null, 2)}</pre>
    </>
  );
}
