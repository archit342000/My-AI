import { describe, expect, it } from 'vitest';
import { render, screen } from '@testing-library/react';
import { qrPath } from '../../lib/qr';
import { QrCode } from './QrCode';

describe('QrCode', () => {
  it('draws the code as one labelled image holding one path', () => {
    render(<QrCode text="myai://pair?p=abc" label="QR code to pair Pixel" />);
    const img = screen.getByRole('img', { name: 'QR code to pair Pixel' });
    const expected = qrPath('myai://pair?p=abc');
    expect(img.getAttribute('viewBox')).toBe(`0 0 ${expected.size} ${expected.size}`);
    const paths = img.querySelectorAll('path');
    expect(paths).toHaveLength(1);
    expect(paths[0]?.getAttribute('d')).toBe(expected.d);
  });

  it('says so, instead of failing, when the text is too long for a code', () => {
    render(<QrCode text={'A'.repeat(3000)} label="QR" />);
    expect(screen.queryByRole('img')).toBeNull();
    expect(screen.getByRole('status').textContent).toContain('too long');
  });
});
