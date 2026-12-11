import { describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import { RunOutput } from './RunOutput';
import { runTime, runWord } from './run-result';

describe('RunOutput', () => {
  it('says Running with no output while the run goes on', () => {
    render(<RunOutput run={{ state: 'running', text: '' }} onClose={() => {}} />);
    expect(screen.getByText('Running')).toBeInTheDocument();
    expect(screen.queryByText('It printed nothing.')).toBeNull();
  });

  it('says Passed with the time taken and the output in a mono block', () => {
    render(<RunOutput run={{ state: 'done', text: '1 passed', ms: 1840 }} onClose={() => {}} />);
    expect(screen.getByText('Passed')).toBeInTheDocument();
    expect(screen.getByText('1.8 s')).toBeInTheDocument();
    expect(screen.getByText('Output')).toBeInTheDocument();
    expect(screen.getByText('1 passed').tagName).toBe('PRE');
  });

  it('says Errors for a failed run and Timed out only for an error that says so', () => {
    expect(runWord({ state: 'failed', text: 'Error: boom' }).word).toBe('Errors');
    expect(runWord({ state: 'failed', text: 'Error: the run timed out after 30 s' }).word).toBe(
      'Timed out',
    );
    // A thrown API error does not start with "Error:", and a passing script may print the words.
    expect(runWord({ state: 'failed', text: 'The file could not be run.' }).word).toBe('Errors');
    expect(runWord({ state: 'done', text: 'request timed out, retrying' }).word).toBe('Passed');
  });

  it('writes a quick run in milliseconds', () => {
    expect(runTime(420)).toBe('420 ms');
    // rounded before it is compared, so a hair under a second never reads "1000 ms"
    expect(runTime(999.6)).toBe('1.0 s');
  });

  it('closes from its button', () => {
    const onClose = vi.fn();
    render(<RunOutput run={{ state: 'done', text: '', ms: 5 }} onClose={onClose} />);
    expect(screen.getByText('It printed nothing.')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Close the output' }));
    expect(onClose).toHaveBeenCalled();
  });
});
