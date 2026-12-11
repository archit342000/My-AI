import { Sources } from '@archit342000/console-react';
import type { AnswerSource } from '../../api/types';
import { sourcesFigure, toSourceRows } from '../../lib/answer-sources';

/** What an answer cited, folded shut under it (rule book 7.10): the library's `Sources`. */
export function ReplySources({ sources }: { sources: AnswerSource[] }) {
  if (sources.length === 0) return null;
  return <Sources sources={toSourceRows(sources)} figure={sourcesFigure(sources)} />;
}
