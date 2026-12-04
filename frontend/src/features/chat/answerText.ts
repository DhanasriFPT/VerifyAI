import type { Reply } from './api';

/** The answer as plain text, with its sources. */
export function answerText(reply: Reply): string {
  const block = (title: string, lines: string[]) => (lines.length ? [`${title}:`, ...lines.map((l) => `- ${l}`)] : []);
  return [
    reply.answer,
    ...block('Recorded', reply.facts.map((f) => f.text)),
    ...block(
      'Differences',
      (reply.discrepancies ?? []).map((d) => `${d.field}. Entered: ${d.entered_value}. Documents: ${d.evidence_value}. ${d.explanation}`),
    ),
    ...block('AI explanation', (reply.explanations ?? []).map((e) => e.text)),
    ...block('Suggested', reply.suggested_actions.map((a) => `${a.label}. ${a.reason}`)),
    ...(reply.warning ? [`Note: ${reply.warning}`] : []),
    ...block('Sources', reply.citations.map((c) => c.display_label)),
  ].join('\n');
}
