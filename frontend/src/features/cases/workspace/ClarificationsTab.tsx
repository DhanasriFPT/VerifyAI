import { CheckCircle2, Clock, FileText, MessageSquarePlus, Reply } from 'lucide-react';
import { useState } from 'react';
import { Button, EmptyState, ErrorState, StatusBadge, type StatusTone } from '../../../design-system';
import { formatDateTime } from '../../../lib/format';
import { linkClass } from '../../../lib/linkStyles';
import { problemMessage } from '../../../lib/problems';
import { hasPermission, useMe } from '../../auth/useAuth';
import { usePreliminaryReview, type Clarification, type Discrepancy, type DiscrepancyReview } from '../../discrepancies/api';
import { ClarificationModal, ResolveModal } from '../../discrepancies/ReviewModals';
import type { CaseDetail } from '../api';
import { Block, Stats, TabSkeleton } from './shared';

type ClarStatus = 'pending' | 'responded' | 'resolved';

const STATUS: Record<ClarStatus, { label: string; tone: StatusTone }> = {
  pending: { label: 'Pending candidate response', tone: 'incomplete' },
  responded: { label: 'Candidate responded', tone: 'review' },
  resolved: { label: 'Resolved', tone: 'ok' },
};

function statusOf(x: Clarification, reviews: Map<string, DiscrepancyReview>): ClarStatus {
  if (x.status === 'OPEN') return 'pending';
  return x.discrepancy_ids.every((id) => reviews.get(id)?.state === 'RESOLVED') ? 'resolved' : 'responded';
}

/** The candidate clarification workflow: requests, responses, additional evidence, resolution. */
export default function ClarificationsTab({ c }: { c: CaseDetail }) {
  const me = useMe().data;
  const canDownload = hasPermission(me, 'documents:read');
  const q = usePreliminaryReview(c.id, c.submitted_at !== null);
  const [creating, setCreating] = useState(false);
  const [resolving, setResolving] = useState<{ d: Discrepancy; r: DiscrepancyReview; evidence: boolean } | null>(null);
  const [expanded, setExpanded] = useState<Set<string>>(new Set());

  if (!c.submitted_at)
    return <Block title="Clarifications"><EmptyState title="No clarifications" description="The candidate has not submitted their information yet." /></Block>;
  if (q.isPending) return <TabSkeleton label="Loading clarifications" />;
  if (q.isError) return <ErrorState description={problemMessage(q.error)} onRetry={() => void q.refetch()} />;

  const run = q.data.run;
  const review = q.data.review;
  const items = review?.clarifications ?? [];
  const reviews = new Map(review?.discrepancies.map((r) => [r.discrepancy_id, r]));
  const titles = new Map(run?.discrepancies.map((d) => [d.id, d]));
  const unresolved = run?.discrepancies.filter((d) => reviews.get(d.id)?.state !== 'RESOLVED') ?? [];
  const counts = { pending: 0, responded: 0, resolved: 0 };
  items.forEach((x) => counts[statusOf(x, reviews)]++);

  return (
    <div className="flex flex-col gap-4">
      <Stats
        label="Clarification summary"
        items={[
          { label: 'Pending candidate response', value: counts.pending, icon: <Clock aria-hidden="true" width={14} height={14} /> },
          { label: 'Candidate responded', value: counts.responded, icon: <Reply aria-hidden="true" width={14} height={14} /> },
          { label: 'Resolved', value: counts.resolved, icon: <CheckCircle2 aria-hidden="true" width={14} height={14} /> },
        ]}
      />

      <Block
        title="Clarification requests"
        description="The candidate sees only the message and replies through a new single-use link."
        actions={
          review?.can_act &&
          unresolved.length > 0 && (
            <Button onClick={() => setCreating(true)}>
              <MessageSquarePlus aria-hidden="true" width={16} height={16} />
              New Clarification
            </Button>
          )
        }
      >
        {items.length === 0 ? (
          <EmptyState title="No clarification requests yet" />
        ) : (
          <ol aria-label="Clarification requests" className="flex flex-col gap-3">
            {items.map((x) => {
              const st = statusOf(x, reviews);
              const open = expanded.has(x.id);
              const related = x.discrepancy_ids.map((id) => titles.get(id)).filter((d): d is Discrepancy => Boolean(d));
              const toResolve = related.find((d) => reviews.get(d.id)?.state !== 'RESOLVED');
              const toResolveReview = toResolve ? reviews.get(toResolve.id) : undefined;
              return (
                <li key={x.id} className="rounded-lg border border-border p-4">
                  <div className="flex flex-wrap items-start justify-between gap-2">
                    <p className="text-meta text-ink-secondary">
                      Requested by {x.requested_by_name ?? 'Analyst'} · {formatDateTime(x.created_at)}
                    </p>
                    <StatusBadge tone={STATUS[st].tone} label={STATUS[st].label} />
                  </div>
                  <p className="mt-2 text-meta text-ink-secondary">
                    Related discrepancy: {related.map((d) => d.title).join('; ') || '-'}
                  </p>
                  <p className="mt-2 whitespace-pre-line text-body text-ink">
                    <span className="font-semibold">Question: </span>
                    {x.message}
                  </p>
                  {open && (
                    <div className="mt-2 flex flex-col gap-2">
                      <p className="whitespace-pre-line rounded-md bg-canvas px-3 py-2 text-body text-ink">
                        <span className="font-semibold">Candidate response{x.responded_at && ` (${formatDateTime(x.responded_at)})`}: </span>
                        {x.response_text ?? 'No response yet.'}
                      </p>
                      <div>
                        <p className="text-meta font-semibold text-ink-secondary">Additional evidence</p>
                        {x.attachments.length === 0 ? (
                          <p className="text-body text-ink-secondary">None.</p>
                        ) : (
                          <ul aria-label="Additional evidence" className="flex flex-col gap-1">
                            {x.attachments.map((a) => (
                              <li key={a.document_id} className="flex items-center gap-2 text-body">
                                <FileText aria-hidden="true" width={16} height={16} className="text-ink-secondary" />
                                {canDownload ? (
                                  <a className={linkClass} href={`/api/v1/cases/${c.id}/documents/${a.document_id}/versions/${a.version_id}/content`}>
                                    {a.label}: {a.original_filename}
                                  </a>
                                ) : (
                                  <span>
                                    {a.label}: {a.original_filename}
                                  </span>
                                )}
                              </li>
                            ))}
                          </ul>
                        )}
                      </div>
                      <p className="text-body text-ink">
                        <span className="font-semibold">Resolution: </span>
                        {related.map((d) => `${d.title}: ${reviews.get(d.id)?.resolution?.label ?? 'awaiting decision'}`).join('; ') || '-'}
                      </p>
                    </div>
                  )}
                  <div className="mt-3 flex flex-wrap gap-2 border-t border-border pt-3">
                    <Button
                      variant="secondary"
                      aria-expanded={open}
                      onClick={() =>
                        setExpanded((s) => {
                          const next = new Set(s);
                          if (open) next.delete(x.id);
                          else next.add(x.id);
                          return next;
                        })
                      }
                    >
                      {open ? 'Hide response' : 'View Response'}
                    </Button>
                    {review?.can_act && toResolve && toResolveReview && (
                      <Button
                        variant="ghost"
                        onClick={() => setResolving({ d: toResolve, r: toResolveReview, evidence: x.attachments.length > 0 })}
                      >
                        Resolve
                      </Button>
                    )}
                  </div>
                </li>
              );
            })}
          </ol>
        )}
      </Block>

      {creating && <ClarificationModal caseId={c.id} discrepancies={unresolved} onClose={() => setCreating(false)} />}
      {resolving && (
        <ResolveModal
          caseId={c.id}
          discrepancy={resolving.d}
          review={resolving.r}
          hasAdditionalEvidence={resolving.evidence}
          onClose={() => setResolving(null)}
        />
      )}
    </div>
  );
}
