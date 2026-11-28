import { CheckCircle2, CircleDot, MessageSquare, RotateCcw } from 'lucide-react';
import { useMemo, useState } from 'react';
import { Badge, Button, Drawer, EmptyState, ErrorState, StatusBadge, type StatusTone } from '../../../design-system';
import { formatDate } from '../../../lib/format';
import { problemMessage } from '../../../lib/problems';
import { usePreliminaryReview, type Discrepancy, type DiscrepancyReview } from '../../discrepancies/api';
import { DiscrepancyList } from '../../discrepancies/DiscrepancyList';
import { CODE_LABELS, IMPACT } from '../../discrepancies/presentation';
import { RuleAssessment, SeverityBadge } from '../../discrepancies/RuleAssessment';
import { ClarificationModal, ResolveModal } from '../../discrepancies/ReviewModals';
import type { CaseDetail } from '../api';
import { Block, FilterBar, Stats, TabSkeleton } from './shared';

type Status = 'open' | 'follow-up' | 'clarification' | 'resolved';

const STATUS: Record<Status, { label: string; tone: StatusTone }> = {
  open: { label: 'Open', tone: 'neutral' },
  'follow-up': { label: 'Needs follow-up', tone: 'review' },
  clarification: { label: 'Clarification requested', tone: 'incomplete' },
  resolved: { label: 'Resolved', tone: 'ok' },
};

const UAN_CODES = new Set(['UAN_EMPLOYER_MISMATCH', 'UAN_PERIOD_MISMATCH']);
const AREA: Record<Discrepancy['subject_type'], string> = {
  CASE: 'Case',
  PROFILE: 'Identity',
  EMPLOYMENT: 'Employment',
  EDUCATION: 'Education',
  DOCUMENT: 'Documents',
};

function statusOf(r: DiscrepancyReview | undefined): Status {
  if (!r) return 'open';
  if (r.state === 'RESOLVED') return 'resolved';
  if (r.clarification_request_ids.length > 0) return 'clarification';
  return r.state === 'FOLLOW_UP' ? 'follow-up' : 'open';
}

function areaOf(d: Discrepancy): string {
  return UAN_CODES.has(d.code) ? 'UAN/EPFO evidence' : AREA[d.subject_type];
}

function values(d: Discrepancy) {
  const declared = d.evidence.find((e) => e.source === 'CANDIDATE_DECLARED');
  const docs = d.evidence.filter((e) => e.source === 'DOCUMENT');
  const docValues = [...new Set(docs.map((e) => e.value).filter((v): v is string => v !== null))];
  return {
    candidate: declared?.value ?? null,
    evidence: docValues.join(' / ') || null,
    sources: [...new Set(docs.map((e) => e.label))],
  };
}

export default function DiscrepanciesTab({ c }: { c: CaseDetail }) {
  const q = usePreliminaryReview(c.id, c.submitted_at !== null);
  const [filter, setFilter] = useState<'all' | Status>('all');
  const [openId, setOpenId] = useState<string | null>(null);
  const [dialog, setDialog] = useState<{ kind: 'resolve' | 'clarify'; id: string } | null>(null);

  const run = q.data?.run;
  const review = q.data?.review ?? null;
  const byId = useMemo(() => new Map(review?.discrepancies.map((r) => [r.discrepancy_id, r])), [review]);
  const rows = useMemo(
    () => (run?.discrepancies ?? []).map((d) => ({ d, status: statusOf(byId.get(d.id)) })),
    [run, byId],
  );

  if (!c.submitted_at)
    return <Block title="Discrepancies"><EmptyState title="No discrepancies yet" description="The candidate has not submitted their information and documents." /></Block>;
  if (q.isPending) return <TabSkeleton label="Loading discrepancies" />;
  if (q.isError) return <ErrorState description={problemMessage(q.error)} onRetry={() => void q.refetch()} />;
  if (!run)
    return (
      <Block title="Discrepancies">
        <EmptyState title="The comparison has not run yet" description="Discrepancies appear after extraction review is completed and the comparison runs." />
      </Block>
    );

  const count = (s: Status) => rows.filter((r) => r.status === s).length;
  const visible = filter === 'all' ? rows : rows.filter((r) => r.status === filter);
  const active = openId ? run.discrepancies.find((d) => d.id === openId) : undefined;
  const dialogItem = dialog ? run.discrepancies.find((d) => d.id === dialog.id) : undefined;
  const dialogReview = dialog ? byId.get(dialog.id) : undefined;
  const withEvidence = new Set(review?.clarifications.filter((x) => x.attachments.length > 0).flatMap((x) => x.discrepancy_ids) ?? []);

  return (
    <div className="flex flex-col gap-4">
      <Stats
        label="Discrepancy summary"
        items={[
          { label: 'Open', value: count('open'), icon: <CircleDot aria-hidden="true" width={14} height={14} /> },
          { label: 'Needs follow-up', value: count('follow-up'), icon: <RotateCcw aria-hidden="true" width={14} height={14} /> },
          { label: 'Clarification requested', value: count('clarification'), icon: <MessageSquare aria-hidden="true" width={14} height={14} /> },
          { label: 'Resolved', value: count('resolved'), icon: <CheckCircle2 aria-hidden="true" width={14} height={14} /> },
        ]}
      />

      <FilterBar
        label="Filter discrepancies"
        value={filter}
        onChange={setFilter}
        options={[
          { value: 'all', label: 'All', count: rows.length },
          { value: 'open', label: 'Open', count: count('open') },
          { value: 'follow-up', label: 'Needs follow-up', count: count('follow-up') },
          { value: 'clarification', label: 'Clarification', count: count('clarification') },
          { value: 'resolved', label: 'Resolved', count: count('resolved') },
        ]}
      />

      {rows.length === 0 ? (
        <Block title="Discrepancies">
          <EmptyState title="No discrepancies found by the rules" description="Authoritative verification with the issuing organisations is still required." />
        </Block>
      ) : visible.length === 0 ? (
        <Block title="Discrepancies">
          <EmptyState title="No discrepancies match this filter" />
        </Block>
      ) : (
        <ul aria-label="Discrepancies" className="flex flex-col gap-3">
          {visible.map(({ d, status }) => {
            const v = values(d);
            const st = STATUS[status];
            return (
              <li key={d.id} className="rounded-lg border border-border bg-card p-4 shadow-card">
                <article aria-label={d.title}>
                  <header className="flex flex-wrap items-start justify-between gap-2">
                    <div className="min-w-0">
                      <h2 className="text-card-title uppercase tracking-wide text-ink">{CODE_LABELS[d.code] ?? d.title}</h2>
                      <p className="text-meta text-ink-secondary">
                        {areaOf(d)} · detected {formatDate(run.created_at)} · rule {d.rule_id}
                      </p>
                    </div>
                    <div className="flex flex-wrap gap-2">
                      {d.severity ? <SeverityBadge severity={d.severity} /> : <StatusBadge tone={IMPACT[d.impact].tone} label={IMPACT[d.impact].label} />}
                      <StatusBadge tone={st.tone} label={st.label} />
                    </div>
                  </header>
                  <dl className="mt-3 grid gap-3 sm:grid-cols-3">
                    <div>
                      <dt className="text-meta text-ink-secondary">Candidate</dt>
                      <dd className="text-body text-ink">{v.candidate ?? <span className="italic text-ink-secondary">Not declared</span>}</dd>
                    </div>
                    <div>
                      <dt className="text-meta text-ink-secondary">Evidence</dt>
                      <dd className="text-body text-ink">{v.evidence ?? <span className="italic text-ink-secondary">Not available</span>}</dd>
                    </div>
                    <div>
                      <dt className="text-meta text-ink-secondary">Sources</dt>
                      <dd className="flex flex-wrap gap-1 text-body text-ink">
                        {v.sources.length ? v.sources.map((s) => <Badge key={s}>{s}</Badge>) : '-'}
                      </dd>
                    </div>
                  </dl>
                  <RuleAssessment d={d} />
                  <div className="mt-3 flex flex-wrap gap-2 border-t border-border pt-3">
                    <Button variant="secondary" onClick={() => setOpenId(d.id)} aria-label={`View evidence: ${d.title}`}>
                      View Evidence
                    </Button>
                    {review?.can_act && status !== 'resolved' && (
                      <Button variant="ghost" onClick={() => setDialog({ kind: 'clarify', id: d.id })} aria-label={`Request clarification: ${d.title}`}>
                        Request Clarification
                      </Button>
                    )}
                    {review?.can_act && byId.get(d.id) && (
                      <Button variant="ghost" onClick={() => setDialog({ kind: 'resolve', id: d.id })} aria-label={`${status === 'resolved' ? 'Change decision' : 'Resolve'}: ${d.title}`}>
                        {status === 'resolved' ? 'Change decision' : 'Resolve'}
                      </Button>
                    )}
                  </div>
                </article>
              </li>
            );
          })}
        </ul>
      )}

      {active && (
        <Drawer open onOpenChange={(o) => !o && setOpenId(null)} size="lg" title={active.title} description={`${areaOf(active)} · ${STATUS[statusOf(byId.get(active.id))].label}`}>
          <DiscrepancyList caseId={c.id} items={[active]} review={review} />
        </Drawer>
      )}
      {dialog?.kind === 'resolve' && dialogItem && dialogReview && (
        <ResolveModal
          caseId={c.id}
          discrepancy={dialogItem}
          review={dialogReview}
          hasAdditionalEvidence={withEvidence.has(dialogItem.id)}
          onClose={() => setDialog(null)}
        />
      )}
      {dialog?.kind === 'clarify' && dialogItem && (
        <ClarificationModal
          caseId={c.id}
          discrepancies={[dialogItem, ...run.discrepancies.filter((d) => d.id !== dialogItem.id && statusOf(byId.get(d.id)) !== 'resolved')]}
          onClose={() => setDialog(null)}
        />
      )}
    </div>
  );
}
