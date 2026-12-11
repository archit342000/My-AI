import { describe, expect, it } from 'vitest';
import { groupOptions } from './option-groups';
import {
  displayModelName,
  formatContextWindow,
  groupModels,
  isChatModel,
  isLlamaCppModel,
  modelDetail,
  modelDisplayNames,
  modelSelectOptions,
  type ModelLike,
} from './model-options';

describe('model picker options (F-25)', () => {
  it('hides non-chat models from the chat list', () => {
    expect(isChatModel('Qwen3.5-4B')).toBe(true);
    expect(isChatModel('embeddinggemma-300m')).toBe(false);
    expect(isChatModel('Nomic-Embedding-v1')).toBe(false);
    expect(isChatModel('placeholder')).toBe(false);
    expect(isChatModel('default')).toBe(false);
  });

  it('orders loaded models first and puts non-chat models under Other', () => {
    const options = modelSelectOptions([
      { id: 'embeddinggemma', status: { value: 'loaded' } },
      { id: 'b-model', status: { value: 'unloaded' } },
      { id: 'a-model', status: { value: 'loading' } },
      { id: 'c-model', status: { value: 'loaded' } },
    ]);
    expect(options.map((o) => o.value)).toEqual([
      'c-model',
      'embeddinggemma',
      'a-model',
      'b-model',
    ]);
    expect(options[1]!.group).toBe('Other');
    expect(options[0]!.group).toBeUndefined();
  });

  it('gives a model on this server a status light and word, and no dot or hint', () => {
    const [loaded, loading, unloaded] = modelSelectOptions([
      { id: 'a', status: { value: 'loaded' } },
      { id: 'b', status: { value: 'loading' } },
      { id: 'c', status: { value: 'unloaded' } },
    ]);
    expect(loaded!.status).toEqual({ label: 'Loaded', tone: 'ok' });
    expect(loading!.status).toEqual({ label: 'Loading', busy: true });
    expect(unloaded!.status).toEqual({ label: 'Not loaded', tone: 'off' });
    for (const o of [loaded!, loading!, unloaded!]) {
      expect('dot' in o).toBe(false);
      expect('hint' in o).toBe(false);
    }
  });

  it('claims nothing for a model whose state the server did not report', () => {
    const [unknown] = modelSelectOptions([{ id: 'a' }]);
    expect('status' in unknown!).toBe(false);
    const [grouped] = modelSelectOptions([
      { id: 'b', provider: { name: 'llamacpp', kind: 'llamacpp' } },
      openai('openai/x'),
    ]);
    expect('status' in grouped!).toBe(false);
  });
});

describe('modelDisplayNames', () => {
  const config = {
    research: { main: 'Qwen/Qwen3-30B-A3B' },
    general: {
      text: 'Google/Gemma4-26B-A4B-it',
      vision: 'Google/Gemma4-vis',
      vision2: 'Google/Gemma4-vis-hi',
      coder: 'Qwen/Qwen3-Coder',
      vision_small: 'Google/Gemma4-26B-A4B-it-small',
    },
  };

  it('names each role as the legacy picker does, with the last path segment of the id', () => {
    const names = modelDisplayNames(config);
    expect(names.get('Qwen/Qwen3-30B-A3B')).toBe('Research Main (Qwen3-30B-A3B)');
    expect(names.get('Google/Gemma4-26B-A4B-it')).toBe('General Text (Gemma4-26B-A4B-it)');
    expect(names.get('Google/Gemma4-vis')).toBe('General Vision (Gemma4-vis)');
    expect(names.get('Google/Gemma4-vis-hi')).toBe('General Vision (High) (Gemma4-vis-hi)');
    expect(names.get('Qwen/Qwen3-Coder')).toBe('General Coder (Qwen3-Coder)');
    expect(names.get('Google/Gemma4-26B-A4B-it-small')).toBe(
      'Vision_small (Gemma4-26B-A4B-it-small)',
    );
  });

  it('keeps the general name when a model is listed in both groups, and skips non-strings', () => {
    const names = modelDisplayNames({
      research: { main: 'x/Same' },
      general: { text: 'x/Same', bad: 3 as unknown as string },
    });
    expect(names.get('x/Same')).toBe('General Text (Same)');
    expect(names.size).toBe(1);
  });

  it('falls back to the id for an unknown model, and for an id without a path', () => {
    const names = modelDisplayNames({ general: { text: 'plain' } });
    expect(displayModelName('other/model', names)).toBe('other/model');
    expect(names.get('plain')).toBe('General Text (plain)');
  });
});

const llama = (id: string, status: string, extra: Partial<ModelLike> = {}): ModelLike => ({
  id,
  status: { value: status },
  provider: { name: 'llamacpp', kind: 'llamacpp' },
  ...extra,
});
const openai = (id: string, extra: Partial<ModelLike> = {}): ModelLike => ({
  id,
  status: { value: 'available' },
  provider: { name: 'openai', kind: 'openai' },
  ...extra,
});

describe('model picker grouped by provider', () => {
  it('groups chat models by provider with llamacpp first and Other last', () => {
    const options = modelSelectOptions([
      llama('embeddinggemma', 'loaded'),
      llama('b-model', 'unloaded'),
      llama('a-model', 'loaded'),
      openai('openai/gpt-4o'),
      openai('openai/text-embedding-3'),
      openai('openai/o3', { capabilities: { embedding: true } }),
    ]);
    expect(options.map((o) => o.value)).toEqual([
      'a-model',
      'b-model',
      'openai/gpt-4o',
      'embeddinggemma',
      'openai/o3',
      'openai/text-embedding-3',
    ]);
    expect(groupOptions(options).map((g) => g.name)).toEqual(['llamacpp', 'openai', 'Other']);
  });

  it('keeps the server order of providers and treats a missing provider as llamacpp', () => {
    const options = modelSelectOptions([
      { id: 'plain', status: { value: 'loaded' } },
      openai('openai/a'),
      {
        id: 'claude',
        status: { value: 'available' },
        provider: { name: 'anthropic', kind: 'anthropic' },
      },
    ]);
    expect(groupOptions(options).map((g) => g.name)).toEqual(['llamacpp', 'openai', 'anthropic']);
    expect(options[0]!.group).toBe('llamacpp');
  });

  it("keeps today's options for an older server without providers", () => {
    const options = modelSelectOptions([{ id: 'a', status: { value: 'loaded' } }]);
    expect(options[0]).toEqual({
      value: 'a',
      label: 'a',
      group: undefined,
      status: { label: 'Loaded', tone: 'ok' },
    });
    expect('detail' in options[0]!).toBe(false);
  });

  it("a provider's model has no status, and a model of this server keeps its own in the grouped list", () => {
    const [local, remote] = modelSelectOptions([
      llama('a-local', 'unloaded'),
      openai('openai/x', { status: { value: 'available' } }),
    ]);
    expect(local!.status).toEqual({ label: 'Not loaded', tone: 'off' });
    expect('status' in remote!).toBe(false);
    expect('dot' in remote!).toBe(false);
    expect('hint' in remote!).toBe(false);
  });

  it('a model that cannot answer chat reads "Cannot answer chat" under Other and shows no status', () => {
    const options = modelSelectOptions([openai('openai/x'), llama('embeddinggemma', 'loaded')]);
    const emb = options.find((o) => o.value === 'embeddinggemma');
    expect(emb!.group).toBe('Other');
    expect(emb!.detail).toBe('Cannot answer chat');
    expect('status' in emb!).toBe(false);
  });

  it('a model under Other keeps one line when the second line is left out', () => {
    const [emb] = modelSelectOptions([llama('embeddinggemma', 'loaded')], { detail: false });
    expect('detail' in emb!).toBe(false);
    // The Speed test (no second line) tests any model on this server, so it keeps the status.
    expect(emb!.status).toEqual({ label: 'Loaded', tone: 'ok' });
  });

  it('leaves the second line out when asked (the Speed test keeps one line)', () => {
    const [o] = modelSelectOptions(
      [llama('a', 'loaded', { context_window: 262144, capabilities: { vision: true } })],
      { detail: false },
    );
    expect('detail' in o!).toBe(false);
    expect(o!.status).toEqual({ label: 'Loaded', tone: 'ok' });
  });

  it('shows the window and capabilities as the detail line', () => {
    const [full] = modelSelectOptions([
      openai('openai/x', {
        context_window: 262144,
        capabilities: { vision: true, tools: true, thinking: true },
      }),
    ]);
    expect(full!.detail).toBe('262k context · vision · tools · thinking');
  });

  it('modelDetail leaves out what is unknown', () => {
    expect(
      modelDetail(
        openai('a', {
          context_window: null,
          capabilities: { vision: false, tools: true, thinking: false },
        }),
      ),
    ).toBe('tools');
    expect(modelDetail(openai('a', { context_window: 8000, capabilities: null }))).toBe(
      '8k context',
    );
    expect(modelDetail(openai('a'))).toBeUndefined();
  });

  it('formatContextWindow', () => {
    expect(formatContextWindow(262144)).toBe('262k');
    expect(formatContextWindow(150000)).toBe('150k');
    expect(formatContextWindow(32768)).toBe('32k');
    expect(formatContextWindow(128000)).toBe('128k');
    expect(formatContextWindow(999999)).toBe('999k');
    expect(formatContextWindow(1000000)).toBe('1M');
    expect(formatContextWindow(1048576)).toBe('1M');
    expect(formatContextWindow(1500000)).toBe('1.5M');
    expect(formatContextWindow(999)).toBe('999');
    expect(formatContextWindow(0)).toBeUndefined();
    expect(formatContextWindow(null)).toBeUndefined();
    expect(formatContextWindow(undefined)).toBeUndefined();
  });

  it('isLlamaCppModel', () => {
    expect(isLlamaCppModel({ id: 'a' })).toBe(true);
    expect(isLlamaCppModel(llama('a', 'loaded'))).toBe(true);
    expect(isLlamaCppModel(openai('a'))).toBe(false);
  });
});

describe('groupModels', () => {
  const remote = (id: string, provider: string): ModelLike => ({
    id,
    provider: { name: provider, kind: 'openai' },
  });
  it('puts the server first, then each provider in the order listed, loaded models first', () => {
    const groups = groupModels<ModelLike>([
      remote('openai/b', 'openai'),
      {
        id: 'z-local',
        provider: { name: 'llamacpp', kind: 'llamacpp' },
        status: { value: 'unloaded' },
      },
      remote('mistral/a', 'mistral'),
      { id: 'a-local', status: { value: 'loaded' } },
      remote('openai/a', 'openai'),
    ]);
    expect(groups.map((g) => [g.name, g.local])).toEqual([
      ['llamacpp', true],
      ['openai', false],
      ['mistral', false],
    ]);
    expect(groups[0]?.models.map((m) => m.id)).toEqual(['a-local', 'z-local']);
    expect(groups[1]?.models.map((m) => m.id)).toEqual(['openai/a', 'openai/b']);
  });
  it("a model with no provider is the server's own, never a group called undefined", () => {
    expect(groupModels<ModelLike>([{ id: 'x' }]).map((g) => g.name)).toEqual(['llamacpp']);
    expect(groupModels<ModelLike>([])).toEqual([]);
  });
});
