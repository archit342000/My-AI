import type { ModelConfig } from '../api/settings';
import type { SelectOption } from '@archit342000/console-react';

/** Minimal shape of a model from `/api/models/` (see api/settings.ts LoadedModel). */
export interface ModelLike {
  id: string;
  /** Absent when the upstream gives no status object (F8): treated as unknown, never a crash. */
  status?: { value: string };
  /** From the `/api/models` contract; absent on an older server (the picker then keeps its old shape). */
  provider?: { name: string; kind: string };
  context_window?: number | null;
  capabilities?: {
    vision?: boolean;
    tools?: boolean;
    thinking?: boolean;
    embedding?: boolean;
  } | null;
}

/** The provider name a model without a provider belongs to when others have one. */
const LLAMACPP = 'llamacpp';

/** Whether a model is served by the local llama.cpp (an older server's models have no provider). */
export function isLlamaCppModel(m: ModelLike): boolean {
  return !m.provider || m.provider.kind === 'llamacpp';
}

/**
 * A context window as "32k" or "1.5M" (a small k, rule book Part 9); nothing for an unknown or non-positive
 * window. A thousand is 1000 and the figure is cut, not rounded, so 32768 reads "32k" and 128000 "128k" as drawn.
 */
export function formatContextWindow(n: number | null | undefined): string | undefined {
  if (typeof n !== 'number' || !Number.isFinite(n) || n <= 0) return undefined;
  if (n < 1000) return String(n);
  if (n >= 1_000_000) return `${Math.floor(n / 100_000) / 10}M`;
  return `${Math.floor(n / 1000)}k`;
}

/** "262k context · vision · tools · thinking": only what is known; undefined when nothing is. */
export function modelDetail(m: ModelLike): string | undefined {
  const window = formatContextWindow(m.context_window);
  const parts: string[] = [];
  if (window) parts.push(`${window} context`);
  if (m.capabilities?.vision) parts.push('vision');
  if (m.capabilities?.tools) parts.push('tools');
  if (m.capabilities?.thinking) parts.push('thinking');
  return parts.length > 0 ? parts.join(' · ') : undefined;
}

/** One heading of the Models list: the server's own models, or one provider's. */
export interface ModelGroup<T> {
  name: string;
  /** The server's own models (llama.cpp): the only ones that are loaded and unloaded here. */
  local: boolean;
  models: T[];
}

/**
 * The models of the Models list under their provider: the server's own first, then each provider in the
 * order the server listed them. A model with no provider (an older server) is the server's own. Within a
 * group loaded models come first, then by id.
 */
export function groupModels<T extends ModelLike>(models: T[]): ModelGroup<T>[] {
  const local: T[] = [];
  const remote = new Map<string, T[]>();
  for (const m of models) {
    const name = m.provider?.name;
    // No provider, or the llama.cpp kind: the server's own.
    if (!name || isLlamaCppModel(m)) local.push(m);
    else remote.set(name, [...(remote.get(name) ?? []), m]);
  }
  const groups: ModelGroup<T>[] = [];
  if (local.length > 0) groups.push({ name: LLAMACPP, local: true, models: sortModels(local) });
  for (const [name, list] of remote) groups.push({ name, local: false, models: sortModels(list) });
  return groups;
}

/** The second line of a model under Other: it is listed, but it cannot answer chat. */
const NOT_CHAT_DETAIL = 'Cannot answer chat';

/** Ids of models that cannot answer chat: embedding models, placeholders and the `default` alias. */
const NON_CHAT = [/embedding/i, /^placeholder$/i, /^default$/i];

export function isChatModel(id: string): boolean {
  return !NON_CHAT.some((pattern) => pattern.test(id));
}

function statusOf(m: ModelLike): string | undefined {
  return m.status?.value;
}

/**
 * The light and word at the end of a picker option: only a model on this server has one, because choosing
 * one that is not loaded means a wait. A provider's model has none, and neither has a model whose state
 * the server did not report (nothing is known, so nothing is claimed).
 */
function statusFor(m: ModelLike): SelectOption['status'] {
  const status = statusOf(m);
  if (!isLlamaCppModel(m) || status === undefined) return undefined;
  if (status === 'loaded') return { label: 'Loaded', tone: 'ok' };
  if (status === 'loading') return { label: 'Loading', busy: true };
  return { label: 'Not loaded', tone: 'off' };
}

/** `{ status }` for an option that has one, nothing otherwise (no `status` key on a provider's model). */
function withStatus(m: ModelLike): Pick<SelectOption, 'status'> {
  const status = statusFor(m);
  return status ? { status } : {};
}

/** Loaded models first, then loading, then the rest; ties sort by id. */
export function sortModels<T extends ModelLike>(models: T[]): T[] {
  const rank = (m: ModelLike) => (statusOf(m) === 'loaded' ? 0 : statusOf(m) === 'loading' ? 1 : 2);
  return [...models].sort((a, b) => rank(a) - rank(b) || a.id.localeCompare(b.id));
}

function isChatEntry(m: ModelLike): boolean {
  return isChatModel(m.id) && !m.capabilities?.embedding;
}

/**
 * Options for the model picker. An older server's list (no provider on any entry) keeps the flat
 * shape: chat models first, loaded ones before the rest, non-chat models under "Other". With
 * providers, chat models are grouped under their provider, providers in the order the server
 * listed them and loaded models first within one (a model without a provider counts as llamacpp).
 * Each has a detail line for its window and capabilities (unless `detail` is false), and every
 * non-chat model goes last under "Other" with the second line "Cannot answer chat" and no status. A
 * model on this server ends in a status (Loaded, Loading, Not loaded); a provider's model has none.
 */
export function modelSelectOptions(
  models: ModelLike[],
  { detail = true }: { detail?: boolean } = {},
): SelectOption[] {
  const withProviders = models.some((m) => m.provider);
  if (!withProviders) {
    return sortModels(models).map((m) => ({
      value: m.id,
      label: m.id,
      group: isChatModel(m.id) ? undefined : 'Other',
      ...withStatus(m),
    }));
  }
  // Grouped by provider, in the order the server listed them (llamacpp first); every non-chat model
  // goes after all chat models so the `Other` heading, which `groupOptions` orders by first sight, is last.
  const providerOf = (m: ModelLike) => m.provider?.name ?? LLAMACPP;
  const position = new Map<string, number>();
  for (const m of models)
    if (!position.has(providerOf(m))) position.set(providerOf(m), position.size);
  const rank = (m: ModelLike) => (statusOf(m) === 'loaded' ? 0 : statusOf(m) === 'loading' ? 1 : 2);
  const ordered = [...models].sort(
    (a, b) =>
      Number(!isChatEntry(a)) - Number(!isChatEntry(b)) ||
      (position.get(providerOf(a)) ?? 0) - (position.get(providerOf(b)) ?? 0) ||
      rank(a) - rank(b) ||
      a.id.localeCompare(b.id),
  );
  return ordered.map((m) => ({
    value: m.id,
    label: m.id,
    group: isChatEntry(m) ? providerOf(m) : 'Other',
    ...(detail ? { detail: isChatEntry(m) ? modelDetail(m) : NOT_CHAT_DETAIL } : {}),
    // In the chat picker a model that cannot answer chat is listed last and says so, so its state is not shown.
    // Where the second line is left out (the Speed test, which tests any model on this server) every row keeps it.
    ...(isChatEntry(m) || !detail ? withStatus(m) : {}),
  }));
}

const ROLE_NAMES: Record<string, string> = {
  main: 'Research Main',
  text: 'General Text',
  vision: 'General Vision',
  vision2: 'General Vision (High)',
  coder: 'General Coder',
};

/**
 * Display names by model id, as the legacy model picker builds them from `/api/models/config`:
 * `<role name> (<last path segment of the id>)`. A model listed in two roles keeps the later one
 * (research roles are read first, then general), as the legacy map does.
 */
export function modelDisplayNames(config: ModelConfig): Map<string, string> {
  const names = new Map<string, string>();
  for (const group of [config.research, config.general]) {
    for (const [role, id] of Object.entries(group ?? {})) {
      if (typeof id !== 'string') continue;
      const base = ROLE_NAMES[role] ?? role.charAt(0).toUpperCase() + role.slice(1);
      names.set(id, `${base} (${id.split('/').pop() || id})`);
    }
  }
  return names;
}

/** The display name of a model id, or the id itself when the config does not name it. */
export function displayModelName(id: string, names: Map<string, string>): string {
  return names.get(id) ?? id;
}
