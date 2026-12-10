import { describe, expect, it } from 'vitest';
import {
  addressHint,
  errorMessage,
  parseContextWindow,
  providerChanges,
  providerKindLabel,
  firstSentence,
  modelsOnSummary,
  providerModelFacts,
  refreshSummary,
  testSummary,
  validateProviderForm,
  withCapability,
} from './provider-form';

describe('validateProviderForm', () => {
  const ok = 'https://api.openai.com/v1';
  it.each([
    ['', false],
    ['   ', false],
    ['a', true],
    ['a'.repeat(64), true],
    ['a'.repeat(65), false],
    ['open/ai', false],
  ])('name %j valid=%s', (name, valid) => {
    expect(validateProviderForm({ name, address: ok }).name === undefined).toBe(valid);
  });

  it('requires an address', () => {
    expect(validateProviderForm({ name: 'a', address: ' ' }).address).toBeTruthy();
    expect(validateProviderForm({ name: 'a', address: ok })).toEqual({});
  });
});

describe('providerChanges', () => {
  const initial = { name: 'openai', base_url: 'https://api.openai.com/v1' };
  it('gives nothing for an unchanged form', () => {
    expect(
      providerChanges(initial, { name: 'openai', address: 'https://api.openai.com/v1' }),
    ).toEqual({});
    expect(
      providerChanges(initial, { name: ' openai ', address: ' https://api.openai.com/v1 ' }),
    ).toEqual({});
  });
  it('gives only what changed', () => {
    expect(providerChanges(initial, { name: 'work', address: initial.base_url })).toEqual({
      name: 'work',
    });
    expect(providerChanges(initial, { name: 'openai', address: 'https://x.test/v1' })).toEqual({
      base_url: 'https://x.test/v1',
    });
  });
});

describe('parseContextWindow', () => {
  it.each(['1e3', '-5', '0', '12.5', 'abc', '99999999999999999999'])('refuses %j', (t) => {
    expect(parseContextWindow(t)).toEqual({ ok: false });
  });
  it('accepts a whole number and an empty box', () => {
    expect(parseContextWindow('262144')).toEqual({ ok: true, value: 262144 });
    expect(parseContextWindow(' 8000 ')).toEqual({ ok: true, value: 8000 });
    expect(parseContextWindow('')).toEqual({ ok: true, value: null });
  });
});

describe('withCapability', () => {
  it('keeps unknown keys', () => {
    expect(
      withCapability({ capabilities: { vision: false, embedding: true } }, 'tools', true),
    ).toEqual({
      vision: false,
      embedding: true,
      tools: true,
    });
  });
  it('treats null as empty', () => {
    expect(withCapability({ capabilities: null }, 'vision', true)).toEqual({ vision: true });
  });
});

describe('refreshSummary', () => {
  const base = {
    ok: true as const,
    added: [] as string[],
    updated: [],
    unchanged: 0,
    missing: [],
    skipped: 0,
    models: [],
  };
  it('says nothing changed for zero', () => {
    expect(refreshSummary(base)).toBe('Nothing changed.');
  });
  it('lists one and many', () => {
    expect(refreshSummary({ ...base, added: ['a'] })).toBe('Added 1.');
    expect(
      refreshSummary({ ...base, added: ['a', 'b', 'c'], updated: ['a'], missing: ['x', 'y'] }),
    ).toBe('Added 3. Updated 1. 2 are no longer listed by the provider.');
    expect(refreshSummary({ ...base, added: ['a', 'b'], missing: ['x'] })).toBe(
      'Added 2. 1 is no longer listed by the provider.',
    );
  });
});

describe('labels and hints', () => {
  it('names the kinds and states the address rules', () => {
    expect(providerKindLabel('openai')).toBe('OpenAI-compatible');
    expect(providerKindLabel('anthropic')).toBe('Anthropic');
    expect(addressHint('openai')).toContain('version path');
    expect(addressHint('openai')).toContain('local network');
    expect(addressHint('anthropic')).toContain('host only');
  });
});

describe('errorMessage and testSummary', () => {
  it('uses the error text, else the fallback', () => {
    expect(errorMessage(new Error('boom'), 'fallback')).toBe('boom');
    expect(errorMessage(new Error(''), 'fallback')).toBe('fallback');
    expect(errorMessage('x', 'fallback')).toBe('fallback');
  });
  it('adds the model count to a good test only', () => {
    expect(testSummary({ ok: true, message: 'Fine.', model_count: 1 })).toBe(
      'Fine. 1 model found.',
    );
    expect(testSummary({ ok: true, message: 'Fine.', model_count: 3 })).toBe(
      'Fine. 3 models found.',
    );
    expect(testSummary({ ok: false, message: 'Down.' })).toBe('Down.');
  });
});

describe('providerModelFacts and modelsOnSummary', () => {
  it('writes what is known, with a small k', () => {
    expect(
      providerModelFacts({ context_window: 128000, capabilities: { vision: true, tools: true } }),
    ).toBe('128k context · vision · tools');
    expect(providerModelFacts({ context_window: null, capabilities: null })).toBe(
      'Nothing known yet',
    );
  });
  it('counts the models that are on', () => {
    expect(modelsOnSummary([])).toBe('no models yet');
    expect(modelsOnSummary([{ enabled: true }, { enabled: false }])).toBe('1 of 2 models on');
    expect(modelsOnSummary([{ enabled: true }])).toBe('1 of 1 model on');
  });
});

describe('words of the provider screens, as drawn', () => {
  it('the address hint tells a new openai provider about the local network, an open one gives the example', () => {
    expect(addressHint('openai')).toBe(
      'Include the version path. A server on the local network cannot be added as OpenAI-compatible.',
    );
    expect(addressHint('openai', true)).toBe(
      'Include the version path, for example https://api.openai.com/v1.',
    );
  });

  it("the server's own provider says only how many models when all are on", () => {
    expect(modelsOnSummary([{ enabled: true }, { enabled: true }], true)).toBe('2 models');
    expect(modelsOnSummary([{ enabled: true }, { enabled: false }], true)).toBe('1 of 2 models on');
    expect(modelsOnSummary([{ enabled: true }, { enabled: true }])).toBe('2 of 2 models on');
  });

  it('a result sentence is cut after its first sentence', () => {
    expect(firstSentence('openai accepted the request. 6 models found.')).toEqual({
      lead: 'openai accepted the request.',
      rest: ' 6 models found.',
    });
    expect(firstSentence('Nothing changed.')).toEqual({ lead: 'Nothing changed.', rest: '' });
    expect(firstSentence('no full stop')).toEqual({ lead: '', rest: 'no full stop' });
  });
});
