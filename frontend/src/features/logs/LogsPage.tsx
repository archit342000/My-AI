import { Fragment, useMemo, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Link } from 'react-router';
import { HomeLink } from '../../app/DeadEnds';
import { PageTitle } from '../../app/PageTitle';
import { ApiError } from '../../api/client';
import { Icon } from '../../components/icons/Icon';
import {
  Button,
  DeadEnd,
  EmptyState,
  FilterChip,
  FilterChips,
  IconButton,
  Input,
  Notice,
  Row,
  Rows,
  SearchBox,
  SegmentedControl,
  Select,
} from '@archit342000/console-react';
import { clockTimeSeconds, fullDateTime, toDate } from '../../lib/format-time';
import { useIsAdmin } from '../../state/user-store';
import { levelOf, logSummary, rowKeys, type LogLevel, type LogTone } from './log-levels';
import { logsApi, toEntries, type LogStream } from './logsApi';

const LIMITS = [50, 100, 200, 500];
const MAX_CHARS = 4000;

const STREAMS: Array<{ value: LogStream; label: string }> = [
  { value: 'network', label: 'Network' },
  { value: 'events', label: 'Events' },
  { value: 'app', label: 'App' },
  { value: 'database', label: 'Database' },
];

/** The chips in the order they are drawn: the ordinary levels first, the chatty one last. */
const CHIP_ORDER: LogLevel[] = ['INFO', 'WARNING', 'ERROR', 'DEBUG'];

const LEVEL_NAME: Record<LogLevel, string> = {
  DEBUG: 'Debug',
  INFO: 'Info',
  WARNING: 'Warning',
  ERROR: 'Error',
};

const TONE_CLASS: Record<LogTone, string | undefined> = {
  neutral: 'off',
  ok: 'ok',
  warn: 'warn',
  bad: 'bad',
};

/** The word beside a level light, so the light never carries the meaning alone. */
const TONE_WORD: Record<LogTone, string> = {
  neutral: 'Info',
  ok: 'OK',
  warn: 'Warning',
  bad: 'Failed',
};

/** The word for a level: its name when the entry has one, else what its tone says. */
function levelWord(tone: LogTone, level: LogLevel | null): string {
  return level ? LEVEL_NAME[level] : TONE_WORD[tone];
}

/** A level as a light and a word. Nothing to flag (info) is a word alone, as drawn. */
function Level({ tone, level }: { tone: LogTone; level: LogLevel | null }) {
  return (
    <span className="logs-level-cell">
      {tone === 'neutral' ? null : (
        <span className={`led ${TONE_CLASS[tone] ?? ''}`} aria-hidden="true" />
      )}
      {levelWord(tone, level)}
    </span>
  );
}

/** The whole entry, cut when it is huge. */
function EntryBody({ text }: { text: string }) {
  return (
    <pre className="logs-json" tabIndex={0}>
      {text.length > MAX_CHARS
        ? `${text.slice(0, MAX_CHARS)}\n\u2026 (${Math.round(text.length / 1024)} KB in all)`
        : text}
    </pre>
  );
}

/** The way to the chat an entry belongs to. */
function ChatLink({ chatId }: { chatId: string }) {
  return (
    <Link className="ui-button ui-button--link" to={`/chat/${encodeURIComponent(chatId)}`}>
      Open the chat
    </Link>
  );
}

/** Logs: network calls, events, app log lines and database rows. Admin only. */
export function LogsPage() {
  const isAdmin = useIsAdmin();
  // The content is a separate component so none of its queries are even created for a user.
  return isAdmin ? (
    <LogsContent />
  ) : (
    <DeadEnd drawing="gone" title="Not available" actions={<HomeLink />}>
      The logs are only available to the administrator.
    </DeadEnd>
  );
}

function LogsContent() {
  const [stream, setStream] = useState<LogStream>('network');
  const [limit, setLimit] = useState(100);
  const [filter, setFilter] = useState('');
  const [table, setTable] = useState('chats');
  const [chatId, setChatId] = useState('');
  // The levels shown: all but the chatty debug lines, as drawn.
  const [levels, setLevels] = useState<Set<LogLevel>>(new Set(['INFO', 'WARNING', 'ERROR']));
  // Rows are open by their stable key, not their position: the list refreshes every few seconds.
  const [open, setOpen] = useState<Set<string>>(new Set());

  const tables = useQuery({
    queryKey: ['log-tables'],
    queryFn: logsApi.dbTables,
    enabled: stream === 'database',
  });
  const data = useQuery({
    queryKey: ['logs', stream, limit, table, chatId],
    queryFn: async () => {
      if (stream === 'database') return logsApi.dbRows(table, chatId, limit);
      return logsApi.stream(stream, limit);
    },
    enabled: stream !== 'database' || Boolean(chatId),
    refetchInterval: 5000,
  });

  // The database log waits until a chat id is typed; that is not a loading state.
  const awaitingChatId = stream === 'database' && !chatId;
  const entries = useMemo(() => toEntries(data.data), [data.data]);
  // Events and the app log carry levels; network calls and database rows do not.
  const hasLevels = stream === 'events' || stream === 'app';
  const visible = useMemo(() => {
    const q = filter.trim().toLowerCase();
    return entries.filter((e) => {
      if (hasLevels && levels.size > 0) {
        // An entry that names no level cannot be filtered by one: it always shows.
        const level = levelOf(e);
        if (level && !levels.has(level)) return false;
      }
      return !q || (typeof e === 'string' ? e : JSON.stringify(e)).toLowerCase().includes(q);
    });
  }, [entries, filter, levels, hasLevels]);
  const rows = useMemo(() => rowKeys(visible), [visible]);
  const entryRows = rows.map(({ entry, key }) => {
    const summary = logSummary(entry);
    const isOpen = open.has(key);
    return {
      key,
      summary,
      level: levelOf(entry),
      isOpen,
      date: toDate(summary.when),
      // Only an open entry shows its text, so only an open entry is turned into text.
      text: !isOpen
        ? ''
        : typeof entry === 'string'
          ? entry
          : (JSON.stringify(entry, null, 2) ?? ''),
      toggleLabel:
        `${isOpen ? 'Hide' : 'Show'} the entry: ${summary.source || summary.what} ${summary.detail}`.trim(),
    };
  });

  function toggle<T>(set: Set<T>, value: T): Set<T> {
    const next = new Set(set);
    if (next.has(value)) next.delete(value);
    else next.add(value);
    return next;
  }

  return (
    <div className="logs-page">
      <PageTitle>Logs</PageTitle>
      <div className="logs-tools">
        <SegmentedControl
          label="Which log"
          value={stream}
          onChange={(v) => {
            setStream(v as LogStream);
            setOpen(new Set());
          }}
          options={STREAMS}
        />
        <SearchBox
          label="Filter entries"
          placeholder="Filter entries"
          value={filter}
          onChange={setFilter}
          className="logs-filter"
        />
        <Select
          aria-label="How many to load"
          className="logs-limit"
          value={String(limit)}
          onChange={(v) => setLimit(Number(v))}
          options={LIMITS.map((n) => ({ value: String(n), label: `Last ${n}` }))}
        />
        <Button
          variant="secondary"
          size="sm"
          className="logs-refresh"
          aria-label="Refresh"
          disabled={awaitingChatId}
          loading={data.isRefetching && !data.isPending}
          onClick={() => void data.refetch()}
        >
          <Icon name="refresh-cw" size={16} />
          <span className="logs-refresh__text">Refresh</span>
        </Button>
      </div>

      {stream === 'database' ? (
        <div className="logs-tools">
          <Select
            aria-label="Table"
            className="logs-table-pick"
            value={table}
            onChange={setTable}
            options={[
              ...(tables.data?.chat_tables ?? []),
              ...(tables.data?.global_tables ?? []),
            ].map((t) => ({ value: t, label: t }))}
          />
          <Input
            aria-label="Chat id"
            placeholder="Chat id"
            value={chatId}
            onChange={(e) => setChatId(e.target.value)}
            className="logs-chat-id"
          />
        </div>
      ) : null}

      {hasLevels ? (
        <FilterChips label="Show only these levels" className="logs-levels">
          {CHIP_ORDER.map((level) => (
            <FilterChip
              key={level}
              selected={levels.has(level)}
              onPress={() => setLevels((s) => toggle(s, level))}
            >
              {LEVEL_NAME[level]}
            </FilterChip>
          ))}
        </FilterChips>
      ) : null}

      {awaitingChatId ? (
        <EmptyState
          title="Enter a chat id"
          description="Database rows are loaded one chat at a time."
        />
      ) : data.isError ? (
        <Notice tone="bad" actionLabel="Try again" onAction={() => void data.refetch()}>
          The log could not be loaded.{' '}
          {data.error instanceof ApiError
            ? data.error.message
            : 'Check your connection and try again.'}
        </Notice>
      ) : data.isPending ? (
        <div className="loglist" role="status" aria-label="Loading the log">
          {Array.from({ length: 6 }, (_, i) => (
            <div key={i} className="log-row log-row--placeholder" aria-hidden="true" />
          ))}
        </div>
      ) : visible.length === 0 ? (
        <EmptyState
          drawing={entries.length === 0 ? 'nothing' : 'not-found'}
          title={entries.length === 0 ? 'Nothing logged yet' : 'Nothing matches'}
          description={
            entries.length === 0
              ? 'Entries show up here as they are recorded.'
              : 'Try other words, or switch the level filters off.'
          }
        />
      ) : (
        <>
          <div className="ui-table-box logs-table" data-testid="logs-table">
            <table className="ui-table">
              <thead>
                <tr>
                  <th scope="col">
                    When <Icon name="chevron-down" size={12} className="logs-sort" />
                  </th>
                  <th scope="col">Level</th>
                  <th scope="col">From</th>
                  <th scope="col">What happened</th>
                  <th scope="col">
                    <span className="logs-vh">Open</span>
                  </th>
                </tr>
              </thead>
              <tbody>
                {entryRows.map(({ key, summary, level, isOpen, date, text, toggleLabel }) => (
                  <Fragment key={key}>
                    <tr>
                      <td>
                        {date ? (
                          <time className="dat keep" title={fullDateTime(summary.when)}>
                            {clockTimeSeconds(date)}
                          </time>
                        ) : null}
                      </td>
                      <td>
                        <Level tone={summary.tone} level={level} />
                      </td>
                      <td className="logs-from">{summary.source}</td>
                      <td className="logs-what">{summary.detail || summary.what}</td>
                      <td className="logs-end">
                        {summary.chatId ? <ChatLink chatId={summary.chatId} /> : null}
                        <IconButton
                          icon="chevron-right"
                          size="sm"
                          label={toggleLabel}
                          tooltip={false}
                          aria-expanded={isOpen}
                          className="logs-toggle"
                          onClick={() => setOpen((o) => toggle(o, key))}
                        />
                      </td>
                    </tr>
                    {isOpen ? (
                      <tr>
                        <td colSpan={5} className="logs-body">
                          <EntryBody text={text} />
                        </td>
                      </tr>
                    ) : null}
                  </Fragment>
                ))}
              </tbody>
            </table>
          </div>
          <Rows look="ruled" label="Entries" className="logs-rows">
            {entryRows.map(({ key, summary, level, isOpen, date, text, toggleLabel }) => (
              <Fragment key={key}>
                <Row
                  start={
                    <span className={`led ${TONE_CLASS[summary.tone] ?? ''}`} aria-hidden="true" />
                  }
                  title={summary.detail || summary.what}
                  sub={[
                    date ? clockTimeSeconds(date) : null,
                    summary.source || null,
                    // A light never says it alone: a warning or an error also says its word.
                    summary.tone === 'warn' || summary.tone === 'bad'
                      ? levelWord(summary.tone, level)
                      : null,
                  ]
                    .filter(Boolean)
                    .join(' \u00b7 ')}
                  end={
                    <IconButton
                      icon="chevron-right"
                      size="sm"
                      label={toggleLabel}
                      tooltip={false}
                      aria-expanded={isOpen}
                      className="logs-toggle"
                      onClick={() => setOpen((o) => toggle(o, key))}
                    />
                  }
                />
                {isOpen ? (
                  <div className="logs-body" role="listitem">
                    <EntryBody text={text} />
                    {summary.chatId ? <ChatLink chatId={summary.chatId} /> : null}
                  </div>
                ) : null}
              </Fragment>
            ))}
          </Rows>
        </>
      )}

      {!awaitingChatId && !data.isError && !data.isPending && entries.length > 0 ? (
        <p className="ui-hint logs-count" role="status">
          {visible.length !== entries.length
            ? `${visible.length} of ${entries.length} entries`
            : `${entries.length} ${entries.length === 1 ? 'entry' : 'entries'}`}
        </p>
      ) : null}
    </div>
  );
}
