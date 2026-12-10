import type {
  ModelCapabilities,
  ProviderChanges,
  ProviderKind,
  ProviderModel,
  RefreshResult,
  TestResult,
} from '../api/providers';
import { modelDetail } from './model-options';

export const NAME_MAX = 64;

const KIND_LABEL: Record<ProviderKind, string> = {
  llamacpp: 'llama.cpp',
  openai: 'OpenAI-compatible',
  anthropic: 'Anthropic',
};

export function providerKindLabel(kind: ProviderKind): string {
  return KIND_LABEL[kind];
}

/** What the address field expects, by kind (the server's rules, said where they are typed). */
export function addressHint(kind: ProviderKind, editing = false): string {
  if (kind === 'anthropic') return 'The host only, https://api.anthropic.com';
  if (kind === 'openai') {
    // A new provider is told about the local-network rule; an open one has been through it already.
    return editing
      ? 'Include the version path, for example https://api.openai.com/v1.'
      : 'Include the version path. A server on the local network cannot be added as OpenAI-compatible.';
  }
  return 'The address of the llama.cpp server.';
}

export function addressPlaceholder(kind: ProviderKind): string {
  return kind === 'anthropic' ? 'https://api.anthropic.com' : 'https://api.openai.com/v1';
}

export interface ProviderFormValues {
  name: string;
  address: string;
}

export interface ProviderFormErrors {
  name?: string;
  address?: string;
}

/** One message per invalid field; an empty object means the form may be saved. */
export function validateProviderForm(values: ProviderFormValues): ProviderFormErrors {
  const errors: ProviderFormErrors = {};
  const name = values.name.trim();
  if (!name) errors.name = 'Enter a name for this provider.';
  else if (name.length > NAME_MAX) errors.name = `Use ${NAME_MAX} characters or fewer.`;
  else if (name.includes('/')) errors.name = 'The name cannot contain a slash.';
  if (!values.address.trim()) errors.address = 'Enter the provider address.';
  return errors;
}

/** Only the fields of an edit that differ from what is stored. */
export function providerChanges(
  initial: { name: string; base_url: string },
  values: ProviderFormValues,
): ProviderChanges {
  const changes: ProviderChanges = {};
  const name = values.name.trim();
  const address = values.address.trim();
  if (name !== initial.name) changes.name = name;
  if (address !== initial.base_url) changes.base_url = address;
  return changes;
}

export type ParsedWindow = { ok: true; value: number | null } | { ok: false };

/** A context window box: empty means unknown (null); otherwise a whole positive number. */
export function parseContextWindow(text: string): ParsedWindow {
  const t = text.trim();
  if (t === '') return { ok: true, value: null };
  if (!/^\d+$/.test(t)) return { ok: false };
  const value = Number(t);
  if (!Number.isSafeInteger(value) || value <= 0) return { ok: false };
  return { ok: true, value };
}

/** A model's whole capabilities object with one flag set; other keys (`embedding`) are kept. */
export function withCapability(
  model: Pick<ProviderModel, 'capabilities'>,
  flag: string,
  value: boolean,
): ModelCapabilities {
  return { ...(model.capabilities ?? {}), [flag]: value };
}

/** "Added 2. 1 is no longer listed by the provider." for a successful refresh; "Nothing changed." when nothing did. */
export function refreshSummary(result: Extract<RefreshResult, { ok: true }>): string {
  const parts: string[] = [];
  if (result.added.length > 0) parts.push(`Added ${result.added.length}.`);
  if (result.updated.length > 0) parts.push(`Updated ${result.updated.length}.`);
  if (result.missing.length > 0) {
    parts.push(
      `${result.missing.length} ${result.missing.length === 1 ? 'is' : 'are'} no longer listed by the provider.`,
    );
  }
  return parts.length === 0 ? 'Nothing changed.' : parts.join(' ');
}

/** What is known about a provider's model, for its second line: "128k context · vision · tools". */
export function providerModelFacts(
  model: Pick<ProviderModel, 'context_window' | 'capabilities'>,
): string {
  return modelDetail({ id: '', ...model }) ?? 'Nothing known yet';
}

/** "3 of 5 models on", or "no models yet", for a provider's row. */
export function modelsOnSummary(
  models: Array<Pick<ProviderModel, 'enabled'>>,
  /** The server's own provider: with every model on, only how many there are. */
  own = false,
): string {
  if (models.length === 0) return 'no models yet';
  const on = models.filter((m) => m.enabled).length;
  if (own && on === models.length) return `${on} ${on === 1 ? 'model' : 'models'}`;
  return `${on} of ${models.length} ${models.length === 1 ? 'model' : 'models'} on`;
}

/**
 * A result sentence cut after its first sentence: the answer (bold) and what follows it (plain). Text with
 * no full stop stays whole and plain.
 */
export function firstSentence(text: string): { lead: string; rest: string } {
  const end = text.search(/[.!?](\s|$)/);
  if (end < 0) return { lead: '', rest: text };
  return { lead: text.slice(0, end + 1), rest: text.slice(end + 1) };
}

/** The text of an error, or `fallback` when it carries none. */
export function errorMessage(error: unknown, fallback: string): string {
  return error instanceof Error && error.message ? error.message : fallback;
}

/** The line shown for a test: its message, with the model count when it went through. */
export function testSummary(result: TestResult): string {
  if (!result.ok) return result.message;
  return `${result.message} ${result.model_count} ${result.model_count === 1 ? 'model' : 'models'} found.`;
}
