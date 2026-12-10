import { describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import type { Provider } from '../../api/providers';
import { ProviderList } from './ProviderList';

const provider = (over: Partial<Provider>): Provider => ({
  id: 'p1',
  name: 'openai',
  kind: 'openai',
  base_url: 'https://api.openai.com/v1',
  enabled: true,
  has_key: true,
  models: [
    { provider_id: 'p1', model_id: 'a', context_window: null, capabilities: null, enabled: true },
    { provider_id: 'p1', model_id: 'b', context_window: null, capabilities: null, enabled: false },
  ],
  ...over,
});

function setup(over: Partial<Parameters<typeof ProviderList>[0]> = {}) {
  const props = {
    providers: [provider({}), provider({ id: 'p2', name: 'mistral', enabled: false, models: [] })],
    pending: false,
    failed: false,
    onRetry: vi.fn(),
    onOpen: vi.fn(),
    onNew: vi.fn(),
    ...over,
  };
  render(<ProviderList {...props} />);
  return props;
}

describe('ProviderList', () => {
  it("the server's own provider says only how many models it has", () => {
    setup({
      providers: [
        provider({
          id: 'p0',
          name: 'llamacpp',
          kind: 'llamacpp',
          models: [
            {
              provider_id: 'p0',
              model_id: 'a',
              context_window: null,
              capabilities: null,
              enabled: true,
            },
            {
              provider_id: 'p0',
              model_id: 'b',
              context_window: null,
              capabilities: null,
              enabled: true,
            },
            {
              provider_id: 'p0',
              model_id: 'c',
              context_window: null,
              capabilities: null,
              enabled: true,
            },
          ],
        }),
      ],
    });
    expect(screen.getByRole('button', { name: /llamacpp/ })).toHaveTextContent(
      'llama.cpp · 3 models',
    );
  });

  it('a row says its name, kind, models on and one light with its word, and holds nothing else', () => {
    setup();
    const row = screen.getByRole('button', { name: /openai/ });
    expect(row).toHaveTextContent('OpenAI-compatible · 1 of 2 models on');
    expect(row).toHaveTextContent('On');
    expect(screen.getByRole('button', { name: /mistral/ })).toHaveTextContent(
      'OpenAI-compatible · no models yet',
    );
    expect(screen.getByRole('button', { name: /mistral/ })).toHaveTextContent('Off');
    expect(screen.queryByRole('switch')).toBeNull();
    expect(screen.queryByRole('button', { name: /Test|Refresh|Edit/ })).toBeNull();
  });

  it('pressing a row opens that provider; New provider asks for the form', () => {
    const props = setup();
    fireEvent.click(screen.getByRole('button', { name: /mistral/ }));
    expect(props.onOpen).toHaveBeenCalledWith(expect.objectContaining({ id: 'p2' }));
    fireEvent.click(screen.getByRole('button', { name: 'New provider' }));
    expect(props.onNew).toHaveBeenCalled();
  });

  it('shows a skeleton while loading, and a red notice with Try again on a failure', () => {
    const { unmount } = render(
      <ProviderList
        providers={[]}
        pending
        failed={false}
        onRetry={vi.fn()}
        onOpen={vi.fn()}
        onNew={vi.fn()}
      />,
    );
    expect(screen.getByRole('status', { name: 'Loading the providers' })).toBeTruthy();
    unmount();
    const props = setup({ providers: [], failed: true });
    expect(screen.getByRole('alert')).toHaveTextContent('The providers could not be listed.');
    fireEvent.click(screen.getByRole('button', { name: 'Try again' }));
    expect(props.onRetry).toHaveBeenCalled();
    expect(screen.queryByText('Retry')).toBeNull();
  });
});
