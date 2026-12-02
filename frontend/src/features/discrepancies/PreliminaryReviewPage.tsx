import { RefreshCw } from 'lucide-react';
import { useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import {
  Alert,
  Button,
  Card,
  EmptyState,
  ErrorState,
  LoadingState,
  OutcomeBadge,
  PRELIMINARY_STATUS_PRESENTATION,
  PageHeader,
} from '../../design-system';
import { formatDateTime } from '../../lib/format';
import { linkClass } from '../../lib/linkStyles';
import { problemMessage } from '../../lib/problems';
import { useComparisonCommand, usePreliminaryReview } from './api';
import { CompleteReviewButton } from './CompleteReviewButton';
import { DiscrepancyList, ExplanationBlock } from './DiscrepancyList';
import { ClarificationsPanel, ReviewSummary } from './ReviewPanels';
import { EvidenceChecks, EvidenceViewToggle, type EvidenceView } from './EvidenceChecks';
import { EvidenceMatrix } from './EvidenceMatrix';

export function PreliminaryReviewPage() {
  const { caseId = '' } = useParams();
  const q = usePreliminaryReview(caseId);
  const rerun = useComparisonCommand(caseId, 'rerun');
  const [view, setView] = useState<EvidenceView>('table');
  const back = (
    <Link to={`/cases/${caseId}`} className={linkClass}>
      Back to case
    </Link>
  );

  if (q.isPending) return <LoadingState label="Loading the preliminary comparison" />;
  if (q.isError) return <ErrorState description={problemMessage(q.error)} onRetry={() => void q.refetch()} />;
  const { run } = q.data;

  return (
    <>
      <PageHeader
        title="Preliminary comparison"
        description="Candidate-declared information compared with reviewed document values by fixed, versioned rules. No AI is used for this comparison."
        actions={back}
      />

      {!run ? (
        <Card title="Not run yet">
          <EmptyState
            title="The comparison has not run yet"
            description={
              q.data.pending_values > 0
                ? `${q.data.pending_values} extracted value(s) still need a review decision.`
                : 'Complete extraction review to run the comparison.'
            }
          />
          {q.data.can_complete_extraction_review && (
            <div className="flex justify-center">
              <CompleteReviewButton caseId={caseId} pendingValues={q.data.pending_values} />
            </div>
          )}
        </Card>
      ) : (
        <div className="flex flex-col gap-6">
          <Card
            title="Preliminary outcome"
            actions={
              q.data.can_rerun && (
                <Button variant="secondary" loading={rerun.isPending} onClick={() => rerun.mutate()}>
                  <RefreshCw aria-hidden="true" width={16} height={16} />
                  Run comparison again
                </Button>
              )
            }
          >
            <div className="flex flex-col gap-2">
              <div className="flex flex-wrap items-center gap-3">
                <OutcomeBadge outcome={run.outcome} />
                <span className="text-body text-ink">{PRELIMINARY_STATUS_PRESENTATION[run.outcome].description}</span>
              </div>
              <p className="text-meta text-ink-secondary">
                Run {run.run_no} · {formatDateTime(run.created_at)}
                {run.triggered_by_name && ` · started by ${run.triggered_by_name}`} · Rules {run.ruleset_version}
              </p>
              {rerun.isError && <Alert tone="error">{problemMessage(rerun.error)}</Alert>}
            </div>
          </Card>

          {q.data.review && <ReviewSummary caseId={caseId} review={q.data.review} />}

          <section aria-labelledby="matrix-heading" className="flex flex-col gap-4">
            <h2 id="matrix-heading" className="text-card-title text-ink">
              Evidence matrix
            </h2>
            <p className="text-body text-ink-secondary">
              &ldquo;Possible match&rdquo; means the values are the same only after an approved normalisation (for example
              &ldquo;Private Limited&rdquo; and &ldquo;Pvt Ltd&rdquo;). Any other difference is marked for review.
            </p>
            {run.sections.length > 0 && <EvidenceViewToggle value={view} onChange={setView} />}
            {run.sections.length === 0 ? (
              <EmptyState title="Nothing to compare" />
            ) : (
              run.sections.map((s) => {
                const summary = q.data.review?.section_explanations[s.key];
                return (
                <div key={s.key} className="flex flex-col gap-2">
                  <h3 className="text-body font-semibold text-ink">{s.title}</h3>
                  {summary && <ExplanationBlock explanation={summary} label="Summary of this section" />}
                  {view === 'checks' ? <EvidenceChecks section={s} /> : <EvidenceMatrix caseId={caseId} section={s} />}
                </div>
                );
              })
            )}
          </section>

          <section aria-labelledby="findings-heading" className="flex flex-col gap-4">
            <h2 id="findings-heading" className="text-card-title text-ink">
              Discrepancies ({run.discrepancies.length})
            </h2>
            {run.discrepancies.length === 0 ? (
              <EmptyState
                title="No discrepancies found by the rules"
                description="Authoritative verification with the issuing organisations is still required."
              />
            ) : (
              <DiscrepancyList caseId={caseId} items={run.discrepancies} review={q.data.review} />
            )}
          </section>

          {q.data.review && <ClarificationsPanel caseId={caseId} items={q.data.review.clarifications} />}
        </div>
      )}
    </>
  );
}
