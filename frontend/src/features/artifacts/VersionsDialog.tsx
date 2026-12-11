import { useEffect, useRef, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import {
  artifactsApi,
  type ArtifactVersion,
  type ScopeRef,
  type VersionDiff,
} from '../../api/filesystem';
import {
  Button,
  ConfirmDialog,
  EmptyState,
  Notice,
  Row,
  Rows,
  showToast,
  Tag,
  useMediaQuery,
  PHONE_QUERY,
  Window,
} from '@archit342000/console-react';
import { diffRows, diffSummary } from '../../lib/diff-lines';
import { fullDateTime, whenLabel } from '../../lib/format-time';
import { authorLabel } from '../../lib/labels';

const LINE_CLASS = {
  added: 'versions__line versions__line--added',
  removed: 'versions__line versions__line--removed',
} as const;

type Shown =
  | { kind: 'content'; version: number; content: string }
  | { kind: 'diff'; version: number; diff: VersionDiff };

/** What a version is called in the list: now, its own name, or its number. */
function versionTitle(v: ArtifactVersion, current: number | null): string {
  if (v.version_number === current) return 'Now';
  return v.comment || `Version ${v.version_number}`;
}

/**
 * Version history: the versions on the left and the chosen one on the right; on a phone the list with
 * Restore and Compare with current at its foot, and the chosen version on a screen of its own. The
 * newest earlier version is picked at first. Every call says when it fails.
 */
export function VersionsDialog({
  open,
  onClose,
  artifactId,
  scope,
  onRestored,
}: {
  open: boolean;
  onClose: () => void;
  artifactId: string;
  scope: ScopeRef;
  onRestored: () => void;
}) {
  const versions = useQuery({
    queryKey: ['versions', artifactId],
    queryFn: () => artifactsApi.versions(artifactId, scope),
    enabled: open,
  });
  const currentVersion = useQuery({
    queryKey: ['version-current', artifactId],
    queryFn: () => artifactsApi.currentVersion(artifactId, scope),
    enabled: open,
  });
  const [picked, setPicked] = useState<number | null>(null);
  // On a phone the list and the chosen version are screens of their own.
  const [screen, setScreen] = useState<'list' | 'view'>('list');
  const [shown, setShown] = useState<Shown | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [restoring, setRestoring] = useState<number | null>(null);
  const current = currentVersion.data ?? null;
  // Newest first: the current version is at the top, as drawn.
  const list = [...(versions.data ?? [])].sort((x, y) => y.version_number - x.version_number);
  // Only earlier versions count: a file with just its current version has no history yet.
  const earlier = current === null ? list : list.filter((v) => v.version_number !== current);
  const chosen = list.find((v) => v.version_number === picked) ?? null;

  // A window that is opened again starts from the list.
  useEffect(() => {
    if (!open) {
      // An answer still on its way belongs to the window that was closed.
      request.current += 1;
      setLoading(false);
      setPicked(null);
      setScreen('list');
      setShown(null);
      setError(null);
    }
  }, [open]);

  // Only the newest request may change what is shown: an older answer that arrives late is dropped.
  const request = useRef(0);

  async function view(version: number) {
    const mine = ++request.current;
    setPicked(version);
    setShown(null);
    setError(null);
    setLoading(true);
    try {
      const v = await artifactsApi.version(artifactId, version, scope);
      if (request.current !== mine) return;
      setShown({ kind: 'content', version, content: v.content });
    } catch (e) {
      if (request.current !== mine) return;
      setShown(null);
      setError(e instanceof Error ? e.message : 'That version could not be loaded. Try again.');
    } finally {
      if (request.current === mine) setLoading(false);
    }
  }

  // The newest earlier version is picked at first, once it is known which one is current.
  const firstPick = list.find((v) => v.version_number !== current)?.version_number ?? null;
  useEffect(() => {
    if (!open || picked !== null || firstPick === null) return;
    // Wait for fresh answers: a reopened window starts from what was cached.
    if (currentVersion.isPending || currentVersion.isFetching || versions.isFetching) return;
    void view(firstPick);
    // `view` is recreated every render; this runs when the list or the current version arrives.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [
    open,
    picked,
    firstPick,
    currentVersion.isPending,
    currentVersion.isFetching,
    versions.isFetching,
  ]);

  async function compare(version: number) {
    if (current === null) return;
    const mine = ++request.current;
    setError(null);
    setLoading(true);
    try {
      const diff = await artifactsApi.diff(artifactId, version, current, scope);
      if (request.current !== mine) return;
      setShown({ kind: 'diff', version, diff });
      setScreen('view');
    } catch (e) {
      if (request.current !== mine) return;
      setError(e instanceof Error ? e.message : 'The versions could not be compared. Try again.');
    } finally {
      if (request.current === mine) setLoading(false);
    }
  }

  async function restore(version: number) {
    setRestoring(null);
    try {
      await artifactsApi.restore(artifactId, version, scope);
      showToast(`Version ${version} restored`, 'success');
      onRestored();
      onClose();
    } catch (e) {
      setError(e instanceof Error ? e.message : 'That version could not be restored. Try again.');
    }
  }

  const who = (v: ArtifactVersion) =>
    [authorLabel(v.author), fullDateTime(v.timestamp)].filter(Boolean).join(' · ');
  const saved = (v: ArtifactVersion) => {
    const when = whenLabel(v.timestamp);
    return when ? `Saved ${when}` : 'Saved';
  };
  const comparing = shown?.kind === 'diff' && shown.version === picked;
  const phone = useMediaQuery(PHONE_QUERY);

  return (
    <Window
      open={open}
      onClose={onClose}
      title="Version history"
      rule="solid"
      hideClose={phone}
      topBar
      // On a phone this is a screen of its own: Back goes to the list, and from the list it closes.
      onBack={screen === 'view' ? () => setScreen('list') : phone ? onClose : undefined}
      footer={
        chosen ? (
          <div className="versions__actions">
            <Button
              variant="secondary"
              aria-pressed={comparing}
              disabled={current === null || chosen.version_number === current}
              reason={
                chosen.version_number === current
                  ? 'This is the current version'
                  : 'The current version is not known'
              }
              onClick={() =>
                void (comparing ? view(chosen.version_number) : compare(chosen.version_number))
              }
            >
              Compare with current
            </Button>
            <Button
              variant="primary"
              disabled={chosen.version_number === current}
              reason="This is the current version"
              onClick={() => setRestoring(chosen.version_number)}
            >
              Restore
            </Button>
          </div>
        ) : undefined
      }
    >
      {/* Above both panes, so a failed Restore or Compare is seen on a phone too. */}
      {error ? <Notice tone="bad">{error}</Notice> : null}
      <div className="versions" data-view={screen}>
        <div className="versions__list-side">
          {versions.isPending ? (
            <p className="ui-hint versions__status" role="status">
              Loading the versions
            </p>
          ) : null}
          {versions.isError ? (
            <Notice tone="bad" actionLabel="Try again" onAction={() => void versions.refetch()}>
              The versions could not be loaded.{' '}
              {versions.error instanceof Error ? versions.error.message : ''}
            </Notice>
          ) : null}
          {currentVersion.isError ? (
            <Notice tone="warn">
              It is not known which version is the current one, so versions cannot be compared.
              {currentVersion.error instanceof Error ? ` ${currentVersion.error.message}` : ''}
            </Notice>
          ) : null}
          {versions.data && !currentVersion.isPending && earlier.length === 0 ? (
            <EmptyState
              title="No earlier versions"
              description="A version is kept each time the file is saved."
            />
          ) : null}
          {earlier.length > 0 ? (
            <Rows look="ruled" label="Versions">
              {list.map((v) => (
                <Row
                  key={v.version_number}
                  title={versionTitle(v, current)}
                  sub={
                    // The drawn row says when it was saved; the number, the name and the author stay for a reader of the row.
                    <time title={fullDateTime(v.timestamp)}>
                      {saved(v)}
                      <span className="versions__more">
                        {[
                          ` \u00b7 Version ${v.version_number}`,
                          v.comment && v.comment !== versionTitle(v, current) ? v.comment : null,
                          authorLabel(v.author),
                        ]
                          .filter(Boolean)
                          .join(' \u00b7 ')}
                      </span>
                    </time>
                  }
                  selected={picked === v.version_number}
                  onPress={() => {
                    // A second press on the chosen version opens it (on a phone, its own screen); a
                    // version that did not load is tried again.
                    if (picked === v.version_number && shown !== null && !error) setScreen('view');
                    else void view(v.version_number);
                  }}
                  end={v.version_number === current ? <Tag>Current</Tag> : undefined}
                />
              ))}
            </Rows>
          ) : null}
        </div>

        <div className="versions__view">
          {chosen ? (
            <>
              <div className="versions__bar">
                <div className="versions__who">
                  <span className="versions__name">Version {chosen.version_number}</span>
                  <span className="dat keep">{who(chosen)}</span>
                </div>
              </div>
              {loading && !shown ? (
                <p className="ui-hint versions__status" role="status">
                  Loading version {chosen.version_number}
                </p>
              ) : null}
              {shown?.kind === 'content' ? (
                <pre
                  className="versions__preview font-mono"
                  tabIndex={0}
                  aria-label={`Version ${shown.version}`}
                >
                  {shown.content}
                </pre>
              ) : null}
              {shown?.kind === 'diff' ? (
                <div
                  className="versions__diff"
                  role="group"
                  aria-label={`Version ${shown.version} compared with the current one`}
                >
                  <p className="ui-hint versions__status">{diffSummary(shown.diff)}</p>
                  <pre className="font-mono versions__lines" tabIndex={0}>
                    {diffRows(shown.diff).map((row, i) => (
                      <span key={i} className={LINE_CLASS[row.kind]}>
                        {row.kind === 'added' ? '+ ' : '- '}
                        {row.text}
                        {'\n'}
                      </span>
                    ))}
                  </pre>
                </div>
              ) : null}
            </>
          ) : earlier.length > 0 ? (
            <p className="versions__none">Pick a version to read it.</p>
          ) : null}
        </div>
      </div>
      <ConfirmDialog
        open={restoring !== null}
        title="Restore this version?"
        message={`Version ${restoring ?? ''} becomes the current content of the file. Later versions are kept.`}
        confirmLabel="Restore version"
        onCancel={() => setRestoring(null)}
        onConfirm={() => void restore(restoring ?? 0)}
      />
    </Window>
  );
}
