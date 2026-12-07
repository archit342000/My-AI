import type {
  ModelCapabilities,
  ProviderChanges,
  ProviderKind,
  ProviderModel,
  RefreshResult,
  TestResult,
} from '../api/providers';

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
export function addressHint(kind: ProviderKind): string {
  if (kind === 'anthropic') return 'The host only, https://api.anthropic.com';
  if (kind === 'openai') {
    return 'Include the version path, for example https://api.openai.com/v1. A server on the local network cannot be added as OpenAI-compatible.';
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

/** "Added 3, updated 1, 2 not listed by the provider" for a successful refresh. */
export function refreshSummary(result: Extract<RefreshResult, { ok: true }>): string {
  const parts: string[] = [];
  if (result.added.length > 0) parts.push(`Added ${result.added.length}`);
  if (result.updated.length > 0) parts.push(`updated ${result.updated.length}`);
  if (result.missing.length > 0) {
    parts.push(`${result.missing.length} not listed by the provider`);
  }
  if (parts.length === 0) return 'Nothing changed.';
  const text = parts.join(', ');
  return text.charAt(0).toUpperCase() + text.slice(1);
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
