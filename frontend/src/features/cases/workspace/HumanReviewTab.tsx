import { ArrowRight, CheckCircle2, CircleDot, Flag } from 'lucide-react';
import { Button, EmptyState, ErrorState, Skeleton } from '../../../design-system';
import { problemMessage } from '../../../lib/problems';
import { AgentFindings } from '../../agents/AgentFindings';
import { usePreliminaryReview } from '../../discrepancies/api';
import type { CaseDetail } from '../api';
import ClarificationsTab from './ClarificationsTab';
import { Block, Stats } from './shared';
import type { WorkspaceTab } from './tabs';

/**
 * Human review at a glance: how many findings a person has decided, what is left, and the
 * clarification workflow. Decisions themselves are recorded on the Findings tab.
 */
export default function HumanReviewTab({ c, go }: { c: CaseDetail; go: (tab: WorkspaceTab) => void }) {
  const review = usePreliminaryReview(c.id, c.submitted_at !== null);

  if (!c.submitted_at) {
    return (
      <Block title="Human review">
        <EmptyState title="Nothing to review yet" description="Human review starts after the candidate submits and the documents are processed." />
      </Block>
    );
  }
  if (review.isPending) return <Skeleton lines={4} label="Loading human review" />;
  if (review.isError) return <ErrorState description={problemMessage(review.error)} onRetry={() => void review.refetch()} />;

  const ws = review.data.review;
  const run = review.data.run;
  const total = run?.discrepancies.length ?? 0;
  const open = ws?.open_count ?? 0;
  const followUp = ws?.follow_up_count ?? 0;
  const decided = Math.max(0, total - open);
  const report = ws?.latest_report ?? null;

  return (
    <div className="flex flex-col gap-4">
      {!run ? (
        <Block title="Human review">
          <EmptyState
            title="The comparison has not run yet"
            description={
              review.data.pending_values > 0
                ? `${review.data.pending_values} extracted values still need confirmation on the Document Analysis tab.`
                : 'Findings appear after extraction review is completed.'
            }
          />
          {review.data.pending_values > 0 && (
            <div className="mt-3 flex justify-center">
              <Button onClick={() => go('ai-review')}>
                Confirm extracted values
                <ArrowRight aria-hidden="true" width={16} height={16} />
              </Button>
            </div>
          )}
        </Block>
      ) : (
        <>
          <Stats
            label="Human review progress"
            items={[
              { label: 'Findings', value: total, icon: <CircleDot aria-hidden="true" width={14} height={14} /> },
              { label: 'Decided by a person', value: decided, icon: <CheckCircle2 aria-hidden="true" width={14} height={14} /> },
              { label: 'Awaiting a decision', value: open, icon: <CircleDot aria-hidden="true" width={14} height={14} /> },
              { label: 'Needs follow-up outside VerifyAI', value: followUp, icon: <Flag aria-hidden="true" width={14} height={14} /> },
            ]}
          />
          <Block
            title="Next step"
            description="People make every decision. Automated findings only show what differs or is missing."
          >
            <div className="flex flex-wrap items-center justify-between gap-3">
              <p className="text-body text-ink">
                {total === 0
                  ? 'The comparison rules found no differences. Review the report and approve it if it is complete.'
                  : open > 0
                    ? `${open} ${open === 1 ? 'finding is' : 'findings are'} waiting for a decision.`
                    : report?.status === 'APPROVED'
                      ? `Report v${report.version_no} was approved by an analyst.`
                      : 'Every finding has a decision. Generate or approve the preliminary report.'}
              </p>
              <div className="flex flex-wrap gap-2">
                {open > 0 && (
                  <Button onClick={() => go('discrepancies')}>
                    Decide findings
                    <ArrowRight aria-hidden="true" width={16} height={16} />
                  </Button>
                )}
                <Button variant="secondary" onClick={() => go('report')}>
                  Preliminary report
                </Button>
              </div>
            </div>
          </Block>
          <Block
            title="AI agent findings"
            description="Each finding with its evidence. A decision here is the same decision as on the Findings tab."
            tone="ai"
          >
            <AgentFindings caseId={c.id} workspace={ws} discrepancies={run.discrepancies} />
          </Block>
        </>
      )}
      <ClarificationsTab c={c} />
    </div>
  );
}
