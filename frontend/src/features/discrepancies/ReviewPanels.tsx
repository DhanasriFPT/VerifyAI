import { FileText, Sparkles } from 'lucide-react';
import { Link } from 'react-router-dom';
import { Alert, Button, Card, OutcomeBadge, StatusBadge } from '../../design-system';
import { formatDateTime } from '../../lib/format';
import { linkClass } from '../../lib/linkStyles';
import { problemMessage } from '../../lib/problems';
import { useGenerateExplanations, type Clarification, type ReviewWorkspace } from './api';

/** Human-review summary: what is left to decide, the outcome implied by decisions, actions. */
export function ReviewSummary({ caseId, review }: { caseId: string; review: ReviewWorkspace }) {
  const explain = useGenerateExplanations(caseId);
  const report = review.latest_report;
  return (
    <Card
      title="Human review"
      description="Analysts decide every discrepancy. The outcome below follows from those decisions and is set on the case only when the report is approved."
      actions={
        review.can_act && (
          <Button variant="secondary" loading={explain.isPending} onClick={() => explain.mutate()}>
            <Sparkles aria-hidden="true" width={16} height={16} />
            Explain discrepancies with AI
          </Button>
        )
      }
    >
      <div className="flex flex-col gap-3">
        <div className="flex flex-wrap items-center gap-3">
          <span className="text-body text-ink">Outcome after review:</span>
          <OutcomeBadge outcome={review.reviewed_outcome} />
        </div>
        <p className="text-body text-ink">
          {review.open_count} awaiting a decision · {review.follow_up_count} need follow-up ·{' '}
          {review.discrepancies.length - review.open_count - review.follow_up_count} resolved
        </p>
        {explain.isSuccess && (
          <Alert tone="ai">
            {explain.data.generated} explanation(s) written.
            {explain.data.template_fallbacks > 0 && ` ${explain.data.template_fallbacks} used standard wording because the AI output was unavailable or not accepted.`}
          </Alert>
        )}
        {explain.isError && <Alert tone="error">{problemMessage(explain.error)}</Alert>}
        <div className="flex flex-wrap items-center gap-3">
          {review.can_act && (
            <Link to={`/cases/${caseId}/assistant`} className={linkClass}>
              Ask the case assistant
            </Link>
          )}
          <Link to={`/cases/${caseId}/report`} className={linkClass}>
            {report ? `Open preliminary report (version ${report.version_no})` : 'Open preliminary report'}
          </Link>
          {report && <StatusBadge tone={report.status === 'APPROVED' ? 'ok' : 'neutral'} label={report.status === 'APPROVED' ? 'Approved' : 'Draft'} />}
        </div>
      </div>
    </Card>
  );
}

/** Clarification requests, the candidate's responses and any additional evidence. */
export function ClarificationsPanel({ caseId, items }: { caseId: string; items: Clarification[] }) {
  if (items.length === 0) return null;
  return (
    <section aria-labelledby="clarifications-heading" className="flex flex-col gap-3">
      <h2 id="clarifications-heading" className="text-card-title text-ink">
        Clarifications ({items.length})
      </h2>
      <ol aria-label="Clarification requests" className="flex flex-col gap-3">
        {items.map((c) => (
          <li key={c.id} className="rounded-lg border border-border bg-card p-4">
            <div className="flex flex-wrap items-start justify-between gap-2">
              <p className="text-meta text-ink-secondary">
                Requested by {c.requested_by_name ?? 'Analyst'} · {formatDateTime(c.created_at)}
              </p>
              <StatusBadge tone={c.status === 'RESPONDED' ? 'ok' : 'incomplete'} label={c.status === 'RESPONDED' ? 'Candidate responded' : 'Waiting for the candidate'} />
            </div>
            <p className="mt-2 whitespace-pre-line text-body text-ink">
              <span className="font-semibold">Message: </span>
              {c.message}
            </p>
            {c.response_text && (
              <p className="mt-2 whitespace-pre-line rounded-md bg-canvas px-3 py-2 text-body text-ink">
                <span className="font-semibold">Candidate response ({formatDateTime(c.responded_at)}): </span>
                {c.response_text}
              </p>
            )}
            {c.attachments.length > 0 && (
              <ul aria-label="Additional evidence" className="mt-2 flex flex-col gap-1">
                {c.attachments.map((a) => (
                  <li key={a.document_id} className="flex items-center gap-2 text-body">
                    <FileText aria-hidden="true" width={16} height={16} className="text-ink-secondary" />
                    <a
                      className={linkClass}
                      href={`/api/v1/cases/${caseId}/documents/${a.document_id}/versions/${a.version_id}/content`}
                    >
                      {a.label}: {a.original_filename}
                    </a>
                    <span className="text-meta text-ink-secondary">Additional evidence · reviewed by people</span>
                  </li>
                ))}
              </ul>
            )}
          </li>
        ))}
      </ol>
    </section>
  );
}
