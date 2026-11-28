import { StatusBadge, type StatusTone } from '../../design-system';
import type { Discrepancy } from './api';
import { ACTION_LABEL } from './presentation';

const SEVERITY: Record<string, { label: string; tone: StatusTone }> = {
  HIGH: { label: 'High', tone: 'error' },
  MEDIUM: { label: 'Medium', tone: 'review' },
  LOW: { label: 'Low', tone: 'incomplete' },
  INFORMATIONAL: { label: 'Informational', tone: 'neutral' },
};

/** Severity badge of a rule finding (runs made before severities existed show none). */
export function SeverityBadge({ severity }: { severity: string | null | undefined }) {
  const s = severity ? SEVERITY[severity] : undefined;
  return s ? <StatusBadge tone={s.tone} label={`Severity: ${s.label}`} /> : null;
}

/**
 * The deterministic assessment of one rule finding: what was compared (normalised forms), the
 * difference and the recommended action. Computed in application code from the evidence only.
 */
export function RuleAssessment({ d }: { d: Discrepancy }) {
  const a = d.details;
  if (!d.recommended_action && !a) return null;
  return (
    <dl className="mt-3 grid gap-x-4 gap-y-1 rounded-md border border-border bg-canvas px-3 py-2 text-meta sm:grid-cols-[11rem_1fr]">
      {a?.left && a.right && (
        <>
          <dt className="text-ink-secondary">Compared</dt>
          <dd className="text-ink">
            {a.left.label}: <span className="font-semibold">{a.left.value ?? '-'}</span>
            {a.left.normalized && a.left.normalized !== a.left.value ? ` (normalised ${a.left.normalized})` : ''}
            {' · '}
            {a.right.label}: <span className="font-semibold">{a.right.value ?? '-'}</span>
            {a.right.normalized && a.right.normalized !== a.right.value ? ` (normalised ${a.right.normalized})` : ''}
          </dd>
        </>
      )}
      {a?.difference && (
        <>
          <dt className="text-ink-secondary">Difference</dt>
          <dd className="text-ink">{a.difference}</dd>
        </>
      )}
      {a?.sources && a.sources.length > 0 && (
        <>
          <dt className="text-ink-secondary">Source</dt>
          <dd className="text-ink">
            {a.sources.map((s) => `${s.label}${s.page ? `, page ${s.page}` : ''}${s.region ? ' (region recorded)' : ''}`).join('; ')}
          </dd>
        </>
      )}
      {d.recommended_action && (
        <>
          <dt className="text-ink-secondary">Recommended action</dt>
          <dd className="font-semibold text-ink">{ACTION_LABEL[d.recommended_action] ?? d.recommended_action}</dd>
        </>
      )}
    </dl>
  );
}
