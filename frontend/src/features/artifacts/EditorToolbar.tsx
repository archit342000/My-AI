import type { ReactNode } from 'react';
import {
  IconButton,
  Menu,
  type MenuEntry,
  SegmentedControl,
  StatusLight,
  TickRule,
} from '@archit342000/console-react';
import type { SaveState } from './useAutoSave';

const SAVE_WORD: Record<SaveState, string> = {
  saved: 'Saved',
  unsaved: 'Saving',
  saving: 'Saving',
  error: 'Not saved',
};

export type EditorMode = 'code' | 'preview';

export interface EditorToolbarProps {
  path: string;
  saveState: SaveState;
  onBack: () => void;
  /** Closes the whole browser; left out where the page gives its own way out. */
  onClose?: () => void;
  mode: EditorMode | null;
  onMode: (mode: EditorMode) => void;
  canUndo: boolean;
  canRedo: boolean;
  onUndo: () => void;
  onRedo: () => void;
  onCopy: () => void;
  /** Why Run is off, or null when the file can be run. */
  runBlocked: string | null;
  running: boolean;
  onRun: () => void;
  /** Why Version history is off, or null. */
  versionsBlocked: string | null;
  onVersions: () => void;
  full: boolean;
  onToggleFull: () => void;
  moreItems: MenuEntry[];
  moreRef?: (el: HTMLButtonElement | null) => void;
}

/** The two bars above the editor: what the file is and whether it is saved, then what can be done to it. */
export function EditorToolbar(p: EditorToolbarProps): ReactNode {
  return (
    <>
      <div className="fb-bar fb-filehead">
        <IconButton
          icon="chevron-left"
          className="fb-back"
          label="Back to the file list"
          tooltip={false}
          onClick={p.onBack}
        />
        <h2 className="fb-name" title={p.path}>
          {p.path.split('/').pop()}
        </h2>
        <StatusLight
          className="fb-state"
          label={SAVE_WORD[p.saveState]}
          tone={p.saveState === 'saved' ? 'ok' : p.saveState === 'error' ? 'bad' : 'neutral'}
          busy={p.saveState === 'saving' || p.saveState === 'unsaved'}
        />
        {p.onClose ? (
          <IconButton
            icon="close"
            className="fb-fileclose"
            label="Close"
            tooltip={false}
            onClick={p.onClose}
          />
        ) : null}
      </div>
      <TickRule />
      <div className="fb-bar fb-acts">
        {p.mode ? (
          <SegmentedControl
            label="How to show the file"
            value={p.mode}
            onChange={(v) => p.onMode(v as EditorMode)}
            options={[
              { value: 'code', label: 'Code' },
              { value: 'preview', label: 'Preview' },
            ]}
          />
        ) : null}
        <span className="fb-acts__gap" />
        <IconButton icon="chevron-left" size="sm" label="Undo" disabled={!p.canUndo} onClick={p.onUndo} />
        <IconButton icon="chevron-right" size="sm" label="Redo" disabled={!p.canRedo} onClick={p.onRedo} />
        <IconButton icon="copy" size="sm" label="Copy" onClick={p.onCopy} />
        <IconButton
          icon="play"
          size="sm"
          label="Run"
          disabled={p.runBlocked !== null || p.running}
          reason={p.runBlocked ?? undefined}
          onClick={p.onRun}
        />
        <IconButton
          icon="clock"
          size="sm"
          label="Version history"
          disabled={p.versionsBlocked !== null}
          reason={p.versionsBlocked ?? undefined}
          onClick={p.onVersions}
        />
        <IconButton
          icon="expand"
          size="sm"
          className="fb-fullbtn"
          label={p.full ? 'Leave full screen' : 'Full screen'}
          aria-pressed={p.full}
          onClick={p.onToggleFull}
        />
        <Menu
          label="More for this file"
          items={p.moreItems}
          trigger={(props) => (
            <IconButton
              icon="more"
              size="sm"
              label="More"
              {...props}
              ref={(el) => {
                props.ref.current = el;
                p.moreRef?.(el);
              }}
            />
          )}
        />
      </div>
    </>
  );
}
