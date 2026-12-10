import { useState, type ReactNode } from 'react';
import { DottedDrawing, useSphereDim, type DrawingName } from '@archit342000/console-react';
import { OnSphere } from './OnSphere';

export interface DeadEndProps {
  drawing: DrawingName;
  /** What happened, in one line: "This chat no longer exists." */
  title: string;
  /** One or two short lines of help. */
  children?: ReactNode;
  /** One row of buttons: the way out first. */
  actions?: ReactNode;
  /** A technical message, kept behind "Show details" (never shown first). */
  details?: string;
}

/**
 * The app's own dead end, kept until the sphere moves to the library (MA-142): the library's `DeadEnd`
 * reports its words to the library's sphere, which is not running yet, so the words would sit on
 * full-strength dots. This one reports them to the app's own sphere through `OnSphere`.
 *
 * A dead end (rule book 7.13): the thing asked for is gone, or something broke. The screen is open,
 * so the sphere shows at full strength and the words sit on it: a dotted drawing, what happened, a
 * line of help and a way out. Error codes stay behind "Show details".
 */
export function DeadEnd({ drawing, title, children, actions, details }: DeadEndProps) {
  useSphereDim('open');
  const [open, setOpen] = useState(false);
  return (
    <div className="dead-end" role="alert">
      <OnSphere className="dead-end__words">
        <DottedDrawing name={drawing} />
        <h1 className="dead-end__title">{title}</h1>
        {children ? <p className="dead-end__text">{children}</p> : null}
        {actions ? <div className="dead-end__actions">{actions}</div> : null}
      </OnSphere>
      {details ? (
        <div className="dead-end__details">
          <button
            type="button"
            className="ui-button ui-button--link"
            aria-expanded={open}
            onClick={() => setOpen((v) => !v)}
          >
            {open ? 'Hide details' : 'Show details'}
          </button>
          {open ? <pre className="dead-end__pre">{details}</pre> : null}
        </div>
      ) : null}
    </div>
  );
}
