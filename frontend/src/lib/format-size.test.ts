import { describe, expect, it } from 'vitest';
import { fileSize } from './format-size';

describe('fileSize', () => {
  it('says bytes under 1 KB, whole KB up to 1 MB and MB with one decimal after that', () => {
    expect(fileSize(0)).toBe('0 B');
    expect(fileSize(900)).toBe('900 B');
    expect(fileSize(1024)).toBe('1 KB');
    expect(fileSize(1025)).toBe('2 KB');
    expect(fileSize(1.5 * 1024 * 1024)).toBe('1.5 MB');
  });
  it('says nothing for a size that is not a number', () => {
    expect(fileSize(Number.NaN)).toBe('');
    expect(fileSize(-1)).toBe('');
  });
});
