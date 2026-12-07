import { useEffect, useRef, useState } from 'react';
import { Button } from '../../components/ui/Button';
import { Field, Input } from '../../components/ui/Field';
import { Modal } from '../../components/ui/Modal';
import { Notice } from '../../components/ui/Notice';
import { showToast } from '../../components/ui/toast-store';
import { PairingResultView } from './PairingResultView';
import { useCreateDevice } from './useDevices';

const MAX_NAME = 80;

/**
 * Pair a phone: name it, create the pairing, then show the QR code, the link and the payload once.
 * The result holds secrets, so it stays inside the create mutation while it is on screen and is
 * dropped (`reset`) when the dialog closes. Closing is refused while the create is running, so a late
 * answer can never arrive for a dialog that is gone.
 */
export function PairDeviceDialog({ open, onClose }: { open: boolean; onClose: () => void }) {
  const create = useCreateDevice();
  const [name, setName] = useState('');
  const body = useRef<HTMLDivElement>(null);
  const resultHeading = useRef<HTMLHeadingElement>(null);
  const errorBox = useRef<HTMLDivElement>(null);
  const link = useRef<HTMLElement>(null);
  const { isPending, isSuccess, isError } = create;

  // Focus never falls to the page when the form goes away: the heading of what replaced it takes it.
  useEffect(() => {
    if (isPending) body.current?.focus();
  }, [isPending]);
  useEffect(() => {
    if (isSuccess) resultHeading.current?.focus();
  }, [isSuccess]);
  useEffect(() => {
    if (isError) errorBox.current?.focus();
  }, [isError]);

  function close() {
    if (isPending) return;
    create.reset();
    setName('');
    onClose();
  }

  function submit() {
    const trimmed = name.trim();
    if (!trimmed || isPending || isSuccess) return;
    create.mutate(trimmed);
  }

  async function copyLink(text: string) {
    try {
      await navigator.clipboard.writeText(text);
      showToast('Link copied', 'success');
    } catch {
      // No clipboard (an insecure page) or it refused: select the text so it can be copied by hand.
      const node = link.current;
      const selection = window.getSelection();
      if (node && selection) {
        const range = document.createRange();
        range.selectNodeContents(node);
        selection.removeAllRanges();
        selection.addRange(range);
      }
      showToast('The link is selected. Copy it by hand.', 'info');
    }
  }

  const result = create.data;
  const blank = name.trim() === '';
  const formId = 'pair-device-form';

  return (
    <Modal
      open={open}
      onClose={close}
      title="Pair a device"
      maxWidth={520}
      footer={
        result ? (
          <Button variant="primary" onClick={close}>
            Done
          </Button>
        ) : (
          <>
            {isPending ? null : (
              <Button variant="ghost" onClick={close}>
                Cancel
              </Button>
            )}
            <Button
              variant="primary"
              type="submit"
              form={formId}
              disabled={blank || isPending}
              reason={blank ? 'Enter a name for the device.' : undefined}
            >
              {isPending ? 'Creating…' : 'Create pairing'}
            </Button>
          </>
        )
      }
    >
      <div ref={body} className="pair" tabIndex={-1}>
        {result ? (
          <PairingResultView
            result={result}
            heading={resultHeading}
            link={link}
            onCopy={() => void copyLink(result.link)}
          />
        ) : (
          <form
            id={formId}
            noValidate
            onSubmit={(e) => {
              e.preventDefault();
              submit();
            }}
          >
            {isError ? (
              <div ref={errorBox} tabIndex={-1} className="pair__error">
                <Notice tone="bad">{create.error.message}</Notice>
              </div>
            ) : null}
            <Field
              label="Device name"
              required
              hint="A label for this phone, for example Pixel 9. You will see it in the list."
            >
              {(c) => (
                <Input
                  {...c}
                  value={name}
                  maxLength={MAX_NAME}
                  disabled={isPending}
                  autoComplete="off"
                  onChange={(e) => setName(e.target.value)}
                />
              )}
            </Field>
          </form>
        )}
      </div>
    </Modal>
  );
}
