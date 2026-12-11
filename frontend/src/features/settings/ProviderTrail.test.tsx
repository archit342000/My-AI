import { describe, expect, it, vi } from 'vitest';
import { fireEvent, screen } from '@testing-library/react';
import { renderWithProviders } from '../../test/render';
import { ProviderTrail } from './ProviderTrail';

describe('ProviderTrail', () => {
  it('names where you are, and the first step is a real address to the Providers list', () => {
    renderWithProviders(<ProviderTrail steps={['openai']} onUp={() => undefined} />, {
      route: '/?settings=providers&provider=p1',
    });
    expect(screen.getByRole('navigation', { name: 'You are here' })).toBeTruthy();
    expect(screen.getByRole('link', { name: 'Providers' })).toHaveAttribute(
      'href',
      '?settings=providers',
    );
    expect(screen.getByText('openai')).toHaveAttribute('aria-current', 'page');
  });

  it('a plain click goes up one level; a modified click keeps the link', () => {
    const onUp = vi.fn();
    renderWithProviders(<ProviderTrail steps={['openai', 'Edit provider']} onUp={onUp} />);
    const link = screen.getByRole('link', { name: 'Providers' });
    fireEvent.click(link, { ctrlKey: true });
    fireEvent.click(link, { metaKey: true });
    expect(onUp).not.toHaveBeenCalled();
    fireEvent.click(link);
    expect(onUp).toHaveBeenCalledTimes(1);
  });
});
