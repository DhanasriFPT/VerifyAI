import { Link } from 'react-router-dom';
import { Card, ErrorState, LoadingState, OutcomeBadge } from '../../design-system';
import { formatDateTime } from '../../lib/format';
import { linkClass } from '../../lib/linkStyles';
import { usePreliminaryReview } from './api';
import { CompleteReviewButton } from './CompleteReviewButton';

const VISIBLE_STATUSES = new Set(['EXTRACTION_REVIEW', 'PRELIMINARY_REVIEW']);

/** Case-detail summary of the preliminary comparison, with the "complete extraction review" step. */
export function PreliminaryReviewCard({ caseId, caseStatus }: { caseId: string; caseStatus: string }) {
  const q = usePreliminaryReview(caseId);
  if (!VISIBLE_STATUSES.has(caseStatus) && !(q.data?.run)) return null;
  return (
    <Card
      title="Preliminary comparison"
      description="Reviewed document values compared with what the candidate declared, using fixed rules."
      className="lg:col-span-2"
    >
      {q.isPending && <LoadingState compact label="Loading the comparison" />}
      {q.isError && <ErrorState onRetry={() => void q.refetch()} />}
      {q.isSuccess && (
        <div className="flex flex-col gap-3">
          {q.data.run ? (
            <>
              <div className="flex flex-wrap items-center gap-3">
                <OutcomeBadge outcome={q.data.run.outcome} />
                <span className="text-body text-ink">
                  {q.data.run.summary.findings === 0
                    ? 'No discrepancies found by the rules.'
                    : `${q.data.run.summary.findings} item(s) for human review.`}
                </span>
              </div>
              <p className="text-meta text-ink-secondary">
                Run {q.data.run.run_no} · {formatDateTime(q.data.run.created_at)}
              </p>
              <Link to={`/cases/${caseId}/preliminary-review`} className={linkClass}>
                Open evidence matrix
              </Link>
            </>
          ) : (
            <>
              <p className="text-body text-ink">
                {q.data.pending_values > 0
                  ? `${q.data.pending_values} extracted value(s) still need a review decision before the comparison can run.`
                  : 'Every extracted value has a review decision. Complete extraction review to run the comparison.'}
              </p>
              {q.data.can_complete_extraction_review && (
                <div>
                  <CompleteReviewButton caseId={caseId} pendingValues={q.data.pending_values} />
                </div>
              )}
            </>
          )}
        </div>
      )}
    </Card>
  );
}
