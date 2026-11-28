import { useState } from 'react';
import { Card, OutcomeBadge, PRELIMINARY_STATUS_PRESENTATION, type PreliminaryOutcome } from '../../design-system';
import type { FindingTypeCount, ReportsSummary } from './api';

/**
 * Report charts drawn with plain SVG/HTML (no chart library). Outcome colours are the approved
 * status colours and always appear next to an icon + label; finding types use one hue (navy).
 * Every chart has a text equivalent: the donut's legend lists counts, the bars carry labels and
 * values, and the reports table below holds the underlying rows.
 */

const OUTCOMES: PreliminaryOutcome[] = ['NO_MISMATCH_DETECTED', 'REVIEW_REQUIRED', 'INCOMPLETE'];
const STROKE: Record<PreliminaryOutcome, string> = {
  NO_MISMATCH_DETECTED: 'stroke-status-ok',
  REVIEW_REQUIRED: 'stroke-status-review',
  INCOMPLETE: 'stroke-status-incomplete',
};

const pct = (n: number, total: number) => (total ? Math.round((n / total) * 100) : 0);

function Tooltip({ text, below = false }: { text: string | null; below?: boolean }) {
  if (!text) return null;
  return (
    <div
      role="status"
      className={`pointer-events-none absolute left-1/2 z-10 -translate-x-1/2 whitespace-nowrap ${below ? 'top-full mt-1' : 'top-0 -translate-y-full'} rounded-md bg-navy px-2 py-1 text-meta text-white shadow-card`}
    >
      {text}
    </div>
  );
}

/** Reports page: share of reports by outcome, with approval counts. */
export function OutcomeDonut({ summary }: { summary: ReportsSummary }) {
  return (
    <OutcomeDonutChart
      counts={{
        NO_MISMATCH_DETECTED: summary.no_mismatch_detected,
        REVIEW_REQUIRED: summary.review_required,
        INCOMPLETE: summary.incomplete,
      }}
      noun="report"
      subtitle={`${summary.reports} report${summary.reports === 1 ? '' : 's'} · ${summary.approved} approved · ${summary.awaiting_approval} awaiting analyst approval`}
    />
  );
}

/** Donut: share by preliminary outcome, total in the centre (reports or cases). */
export function OutcomeDonutChart({
  counts,
  noun,
  title = 'Outcome distribution',
  subtitle,
}: {
  counts: Record<PreliminaryOutcome, number>;
  noun: 'report' | 'case';
  title?: string;
  subtitle?: string;
}) {
  const [hover, setHover] = useState<PreliminaryOutcome | null>(null);
  const total = OUTCOMES.reduce((sum, o) => sum + counts[o], 0);
  const plural = (n: number) => `${noun}${n === 1 ? '' : 's'}`;
  const Noun = `${noun[0]?.toUpperCase()}${noun.slice(1)}s`;
  const size = 180;
  const stroke = 26;
  const r = (size - stroke - 6) / 2; // room for the enlarged hover ring
  const circumference = 2 * Math.PI * r;
  const gap = 2; // surface gap between segments (px along the ring)
  const parts = OUTCOMES.map((o) => ({ o, n: counts[o] })).filter((p) => p.n > 0);
  let offset = 0;
  const label = (o: PreliminaryOutcome, n: number) =>
    `${PRELIMINARY_STATUS_PRESENTATION[o].label}: ${n} ${plural(n)} (${pct(n, total)}%)`;
  const summaryText = OUTCOMES.map((o) => label(o, counts[o])).join('; ');

  return (
    <Card>
      <h2 className="mb-1 text-card-title text-ink">{title}</h2>
      <p className="mb-4 text-meta text-ink-secondary">{subtitle ?? `${total} ${plural(total)}`}</p>
      <div className="flex flex-wrap items-center gap-6">
        <div className="relative mx-auto shrink-0">
          <Tooltip below text={hover ? label(hover, counts[hover]) : null} />
          <svg width={size} height={size} viewBox={`0 0 ${size} ${size}`} role="img" aria-label={`${Noun} by outcome. ${summaryText}`}>
            <circle cx={size / 2} cy={size / 2} r={r} fill="none" strokeWidth={stroke} className="stroke-canvas" />
            <g transform={`rotate(-90 ${size / 2} ${size / 2})`}>
              {parts.map(({ o, n }) => {
                const len = (n / total) * circumference;
                const dash = parts.length > 1 ? Math.max(len - gap, 0.5) : len;
                const el = (
                  <circle
                    key={o}
                    cx={size / 2}
                    cy={size / 2}
                    r={r}
                    fill="none"
                    strokeWidth={hover === o ? stroke + 4 : stroke}
                    className={`${STROKE[o]} cursor-pointer transition-[stroke-width]`}
                    strokeDasharray={`${dash} ${circumference - dash}`}
                    strokeDashoffset={-offset}
                    onMouseEnter={() => setHover(o)}
                    onMouseLeave={() => setHover(null)}
                  >
                    <title>{label(o, n)}</title>
                  </circle>
                );
                offset += len;
                return el;
              })}
            </g>
            <text x="50%" y="47%" textAnchor="middle" className="pointer-events-none fill-ink text-page-title" aria-hidden="true">
              {total}
            </text>
            <text x="50%" y="62%" textAnchor="middle" className="pointer-events-none fill-ink-secondary text-meta" aria-hidden="true">
              {plural(total)}
            </text>
          </svg>
        </div>
        <ul className="flex min-w-[220px] flex-1 flex-col gap-3" aria-label={`${Noun} by preliminary outcome`}>
          {OUTCOMES.map((o) => {
            const n = counts[o];
            return (
              <li
                key={o}
                className="flex items-center justify-between gap-2 rounded-md px-1"
                onMouseEnter={() => setHover(o)}
                onMouseLeave={() => setHover(null)}
              >
                <OutcomeBadge outcome={o} />
                <span className="text-body text-ink">
                  {n} <span className="text-meta text-ink-secondary">({pct(n, total)}%)</span>
                </span>
              </li>
            );
          })}
        </ul>
      </div>
    </Card>
  );
}

/** Ranked horizontal bars: how often each finding type appears in the reports. */
export function FindingsBarChart({ findings }: { findings: FindingTypeCount[] }) {
  const [hover, setHover] = useState<string | null>(null);
  const total = findings.reduce((s, f) => s + f.count, 0);
  const max = Math.max(1, ...findings.map((f) => f.count));
  const shown = findings.slice(0, 8);
  const rest = findings.slice(8).reduce((s, f) => s + f.count, 0);

  return (
    <Card>
      <h2 className="mb-1 text-card-title text-ink">Findings by type</h2>
      <p className="mb-4 text-meta text-ink-secondary">
        {total} finding{total === 1 ? '' : 's'} across these reports, most frequent first. Findings describe what
        differs or is missing; they are not conclusions about the candidate.
      </p>
      {shown.length === 0 ? (
        <p className="text-body text-ink-secondary">No findings in these reports.</p>
      ) : (
        <ul className="flex flex-col gap-3" aria-label="Findings by type">
          {shown.map((f) => {
            const tip = `${f.title}: ${f.count} (${pct(f.count, total)}% of findings)`;
            return (
              <li
                key={f.code}
                className="relative grid grid-cols-1 gap-1 sm:grid-cols-[minmax(0,17rem)_1fr_auto] sm:items-center sm:gap-3"
                onMouseEnter={() => setHover(f.code)}
                onMouseLeave={() => setHover(null)}
                title={tip}
              >
                <span className="text-body text-ink">{f.title}</span>
                <div className="relative h-4" aria-hidden="true">
                  {hover === f.code && <Tooltip text={tip} />}
                  <div
                    className={`h-4 rounded-r-[4px] ${hover === f.code ? 'bg-blue' : 'bg-navy'}`}
                    style={{ width: `${Math.max((f.count / max) * 100, 2)}%` }}
                  />
                </div>
                <span className="text-body text-ink sm:text-right">
                  {f.count} <span className="text-meta text-ink-secondary">({pct(f.count, total)}%)</span>
                </span>
              </li>
            );
          })}
          {rest > 0 && <li className="text-meta text-ink-secondary">Other finding types: {rest}</li>}
        </ul>
      )}
    </Card>
  );
}
