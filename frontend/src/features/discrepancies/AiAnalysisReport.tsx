import { AIBadge, Alert, Badge, StatusBadge } from '../../design-system';
import { formatDateTime } from '../../lib/format';
import { AGENT_STATUS, FINDING_LABEL, PRIORITY_LABEL, checkName } from '../agents/presentation';
import type { AgentReportCheck, AgentReportFinding, ReportAiAnalysis } from './api';

/** The required notice on every AI-assisted report. */
export const AI_REVIEW_NOTICE =
  'AI-Assisted Preliminary Review. Not an official government or third-party BGV verification.';

function Status({ value, map }: { value: string | null; map: typeof FINDING_LABEL }) {
  const s = value ? map[value] : undefined;
  return <StatusBadge tone={s?.tone ?? 'neutral'} label={s?.label ?? 'Not run'} />;
}

function Line({ name, status, item }: { name: string; status: string; item: AgentReportCheck | AgentReportFinding }) {
  return (
    <li className="flex flex-wrap items-start justify-between gap-2 py-2">
      <div className="min-w-0">
        <p className="text-body font-semibold text-ink">
          {checkName(name)}
          {item.values.subject && <span className="font-normal text-ink-secondary"> · {item.values.subject}</span>}
        </p>
        <p className="text-meta text-ink-secondary">
          {item.values.sources.map((v) => `${v.source}: ${v.value ?? 'not available'}`).join(' · ')}
        </p>
        {item.explanation && <p className="text-meta text-ink">{item.explanation}</p>}
      </div>
      <Status value={status} map={FINDING_LABEL} />
    </li>
  );
}

function Lines({ title, children, empty }: { title: string; children: React.ReactNode[]; empty: string }) {
  return (
    <div>
      <h3 className="text-body font-semibold text-ink">{title}</h3>
      {children.length ? (
        <ul aria-label={title} className="flex flex-col divide-y divide-border">
          {children}
        </ul>
      ) : (
        <p className="text-body text-ink-secondary">{empty}</p>
      )}
    </div>
  );
}

/** What the AI agents reported, inside the preliminary report. Recommendations only. */
export function AiAnalysisReport({ analysis }: { analysis: ReportAiAnalysis }) {
  const s = analysis.sections;
  const h = analysis.human_review;
  return (
    <section aria-labelledby="r-ai-analysis" className="rounded-lg border border-border bg-card p-6">
      <div className="mb-3 flex flex-wrap items-center gap-2">
        <h2 id="r-ai-analysis" className="text-card-title text-ink">
          {s?.title ?? 'AI-Assisted Preliminary BGV Report'}
        </h2>
        <AIBadge />
      </div>
      <div className="flex flex-col gap-4">
        <Alert tone="ai">{AI_REVIEW_NOTICE}</Alert>
        {!analysis.current && (
          <Alert tone="warning">The case information changed after this analysis. Run the AI analysis again.</Alert>
        )}
        <p className="text-meta text-ink-secondary">
          Analysis {analysis.analysis_no} · {formatDateTime(analysis.analysed_at)}
        </p>
        {!s ? (
          <p className="text-body text-ink">{analysis.summary}</p>
        ) : (
          <>
            <div>
              <h3 className="text-body font-semibold text-ink">Review priority</h3>
              {s.review_priority ? (
                <>
                  <p className="text-body text-ink">
                    <Badge>{PRIORITY_LABEL[s.review_priority.priority] ?? 'Not available'}</Badge>{' '}
                    {s.review_priority.reasons.join(' ')}
                  </p>
                  <p className="text-meta text-ink-secondary">{s.review_priority.note}</p>
                </>
              ) : (
                <p className="text-body text-ink-secondary">Not available.</p>
              )}
            </div>
            <div>
              <h3 className="text-body font-semibold text-ink">AI explanation</h3>
              <p className="text-body text-ink">{s.ai_explanation}</p>
            </div>
            <Lines title="Documents reviewed" empty="No documents.">
              {s.documents_reviewed.map((d, i) => (
                <li key={i} className="py-2 text-body text-ink">
                  {d.document}: {d.readable ? 'readable' : 'could not be read'}
                  {d.warnings > 0 && `, ${d.warnings} warning(s)`}
                </li>
              ))}
            </Lines>
            <Lines title="Checks performed" empty="None.">
              {s.checks_performed.map((c) => (
                <li key={c.agent} className="flex flex-wrap items-start justify-between gap-2 py-2">
                  <div className="min-w-0">
                    <p className="text-body font-semibold text-ink">{c.agent}</p>
                    <p className="text-meta text-ink-secondary">{c.summary}</p>
                  </div>
                  <Status value={c.status} map={AGENT_STATUS} />
                </li>
              ))}
            </Lines>
            {(
              [
                ['Identity consistency', s.identity_consistency],
                ['Education consistency', s.education_consistency],
                ['Employment consistency', s.employment_consistency],
              ] as const
            ).map(([title, area]) => (
              <Lines key={title} title={title} empty={area.summary}>
                {area.checks.map((c, i) => (
                  <Line key={i} name={c.check} status={c.status} item={c} />
                ))}
              </Lines>
            ))}
            <Lines title="Discrepancies" empty="None found.">
              {s.discrepancies.map((f, i) => (
                <Line key={i} name={f.finding} status={f.classification} item={f} />
              ))}
            </Lines>
            <Lines title="Missing evidence" empty="None.">
              {s.missing_evidence.map((f, i) => (
                <Line key={i} name={f.finding} status={f.classification} item={f} />
              ))}
            </Lines>
          </>
        )}
        <div>
          <h3 className="text-body font-semibold text-ink">Human review status</h3>
          <p className="text-body text-ink">
            {h.status === 'AWAITING_DECISIONS' ? 'Waiting for decisions' : 'Decisions recorded'}: {h.findings} finding(s),{' '}
            {h.awaiting} waiting, {h.follow_up} need follow-up, {h.resolved} resolved.
          </p>
        </div>
      </div>
    </section>
  );
}
