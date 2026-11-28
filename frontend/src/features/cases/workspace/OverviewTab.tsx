import { AlertTriangle, ArrowRight, CheckCircle2, Clock, FileText, Info, Sparkles, UserRound, type LucideIcon } from 'lucide-react';
import { Button, OutcomeBadge, ProgressTracker, Skeleton, StatusBadge } from '../../../design-system';
import { cn } from '../../../lib/cn';
import { formatDate, formatDateTime } from '../../../lib/format';
import { hasPermission, useMe } from '../../auth/useAuth';
import { usePreliminaryReview, type PreliminaryReview } from '../../discrepancies/api';
import { findingTitle } from '../../discrepancies/presentation';
import { useCaseIntelligence, type CaseIntelligence } from '../../review/api';
import { useCaseDocuments, type CaseDetail } from '../api';
import { caseStepIndex, caseStepsWithDates } from '../caseProgress';
import { useCaseScreening, type CaseScreening } from '../screeningApi';
import { needsAttention } from '../screeningPresentation';
import { CASE_STATUS_LABELS } from '../caseStatus';
import { Block } from './shared';
import type { WorkspaceTab } from './tabs';

type Tone = 'review' | 'incomplete' | 'ai' | 'ok' | 'neutral';

interface AttentionItem {
  key: string;
  tone: Tone;
  title: string;
  detail?: string;
  items?: string[];
  action?: { label: string; tab: WorkspaceTab };
}

const TONE: Record<Tone, { icon: LucideIcon; className: string }> = {
  review: { icon: AlertTriangle, className: 'border-status-review/30 bg-status-review-bg/60 text-status-review' },
  incomplete: { icon: Info, className: 'border-status-incomplete/30 bg-status-incomplete-bg/60 text-status-incomplete' },
  ai: { icon: Sparkles, className: 'border-ai-border bg-ai-bg text-ai' },
  ok: { icon: CheckCircle2, className: 'border-status-ok/30 bg-status-ok-bg/60 text-status-ok' },
  neutral: { icon: Clock, className: 'border-border bg-canvas text-ink-secondary' },
};

const CANDIDATE_STEP: Partial<Record<CaseDetail['status'], string>> = {
  INVITED: 'open the invitation link and give consent',
  CONSENT_PENDING: 'review the notice and give consent',
  INFORMATION_PENDING: 'enter personal, employment and education details',
  DOCUMENTS_PENDING: 'upload the required documents and submit',
};

const s = (n: number, one: string, many: string) => (n === 1 ? one : many);

/** Titles with repeats counted: ["End date differs", "Designation differs (2)"]. */
function summarise(titles: string[]): string[] {
  const counts = new Map<string, number>();
  for (const t of titles) counts.set(t, (counts.get(t) ?? 0) + 1);
  return [...counts].map(([t, n]) => (n > 1 ? `${t} (${n})` : t));
}

/** What needs attention, from real case, review and document data only. */
function buildAttention(
  c: CaseDetail,
  review: PreliminaryReview | undefined,
  intel: CaseIntelligence | undefined,
  canManage: boolean,
  screening?: CaseScreening,
): AttentionItem[] {
  const out: AttentionItem[] = [];
  if (c.status === 'DRAFT') {
    out.push({
      key: 'draft',
      tone: 'neutral',
      title: 'The candidate has not been invited yet',
      detail: 'Generate a secure link and share it with the candidate.',
      action: canManage ? { label: 'Generate candidate link', tab: 'details' } : undefined,
    });
  }
  const step = CANDIDATE_STEP[c.status];
  if (step) {
    out.push({
      key: 'candidate',
      tone: 'neutral',
      title: 'Waiting for the candidate',
      detail: `The candidate still needs to ${step}.`,
      action: canManage ? { label: 'Candidate link', tab: 'details' } : undefined,
    });
  }
  if (c.status === 'AI_PROCESSING') {
    out.push({ key: 'processing', tone: 'ai', title: 'Documents are being read', detail: 'Results appear here automatically when processing finishes.', action: { label: 'View documents', tab: 'documents' } });
  }
  if (review && review.pending_values > 0) {
    out.push({
      key: 'values',
      tone: 'ai',
      title: `${review.pending_values} extracted ${s(review.pending_values, 'value needs', 'values need')} confirmation`,
      detail: 'A person confirms or corrects every value before the comparison rules run.',
      action: { label: 'Confirm values', tab: 'ai-review' },
    });
  }
  if (intel) {
    const issues = intel.documents.filter((d) => d.quality && ['LOW_QUALITY', 'INCOMPLETE', 'UNREADABLE'].includes(d.quality));
    if (issues.length) {
      out.push({
        key: 'quality',
        tone: 'incomplete',
        title: `${issues.length} ${s(issues.length, 'document needs', 'documents need')} a clearer copy or a careful look`,
        items: issues.map((d) => `${d.label}: ${d.quality === 'UNREADABLE' ? 'could not be read' : d.quality === 'INCOMPLETE' ? 'pages appear to be missing' : 'low reading quality'}`),
        action: { label: 'Open documents', tab: 'documents' },
      });
    }
    const mismatched = intel.documents.filter((d) => d.type_mismatch);
    if (mismatched.length) {
      out.push({
        key: 'type',
        tone: 'review',
        title: `${mismatched.length} ${s(mismatched.length, 'document reads', 'documents read')} like a different document type`,
        items: mismatched.map((d) => d.label),
        action: { label: 'Open documents', tab: 'documents' },
      });
    }
  }
  const screened = screening?.documents.filter((d) => needsAttention(d.latest?.overall_result)) ?? [];
  if (screened.length) {
    out.push({
      key: 'screening',
      tone: 'review',
      title: `${screened.length} ${s(screened.length, 'document has', 'documents have')} screening indicators to review`,
      detail: 'Automated checks found characteristics a person should look at. They are indicators for a person to review, not conclusions about the document.',
      items: screened.map((d) => {
        const top = (d.latest?.findings ?? []).filter((f) => f.severity !== 'INFORMATIONAL').map((f) => f.title);
        return `${d.label}: ${top.join('; ') || 'review the screening result'}`;
      }),
      action: { label: 'Review documents', tab: 'documents' },
    });
  }
  const run = review?.run;
  const ws = review?.review;
  if (run && ws) {
    const open = run.discrepancies.filter((d) => ws.discrepancies.find((r) => r.discrepancy_id === d.id)?.state === 'OPEN');
    if (open.length) {
      out.push({
        key: 'findings',
        tone: 'review',
        title: `${open.length} ${s(open.length, 'finding requires', 'findings require')} manual review`,
        items: summarise(open.map(findingTitle)),
        action: { label: 'Review findings', tab: 'discrepancies' },
      });
    }
    if (ws.follow_up_count > 0) {
      out.push({
        key: 'follow-up',
        tone: 'incomplete',
        title: `${ws.follow_up_count} ${s(ws.follow_up_count, 'finding needs', 'findings need')} follow-up outside VerifyAI`,
        detail: 'For example, confirmation with the employer or institution.',
        action: { label: 'Open report', tab: 'report' },
      });
    }
    const pending = ws.clarifications.filter((x) => x.status === 'OPEN').length;
    if (pending) {
      out.push({ key: 'clarify', tone: 'neutral', title: 'Waiting for the candidate to answer a clarification', action: { label: 'Human review', tab: 'human-review' } });
    }
    if (ws.latest_report?.status === 'DRAFT' && ws.open_count === 0) {
      out.push({ key: 'report', tone: 'ok', title: 'The preliminary report is ready for analyst approval', action: { label: 'Open report', tab: 'report' } });
    }
  }
  if (c.status === 'READY_FOR_AUTHORITATIVE_VERIFICATION') {
    out.push({
      key: 'authoritative',
      tone: 'ok',
      title: 'Preliminary review complete',
      detail: 'Confirm employment and education directly with the issuing organisations or an authorised BGV provider.',
      action: { label: 'Open report', tab: 'report' },
    });
  }
  return out;
}

function AttentionCard({ item, go }: { item: AttentionItem; go: (tab: WorkspaceTab) => void }) {
  const { icon: Icon, className } = TONE[item.tone];
  const action = item.action;
  return (
    <li className={cn('flex flex-wrap items-start justify-between gap-3 rounded-lg border p-4', className)}>
      <div className="flex min-w-0 gap-3">
        <Icon aria-hidden="true" width={20} height={20} className="mt-0.5 shrink-0" />
        <div className="min-w-0 text-ink">
          <p className="text-button">{item.title}</p>
          {item.detail && <p className="text-body text-ink-secondary">{item.detail}</p>}
          {item.items && (
            <ul className="mt-1 list-disc pl-5 text-body text-ink">
              {item.items.slice(0, 5).map((t) => (
                <li key={t}>{t}</li>
              ))}
              {item.items.length > 5 && <li className="list-none text-ink-secondary">and {item.items.length - 5} more</li>}
            </ul>
          )}
        </div>
      </div>
      {action && (
        <Button variant="secondary" onClick={() => go(action.tab)}>
          {action.label}
          <ArrowRight aria-hidden="true" width={16} height={16} />
        </Button>
      )}
    </li>
  );
}

function SummaryCard({ title, icon: Icon, children, action }: { title: string; icon: LucideIcon; children: React.ReactNode; action?: React.ReactNode }) {
  return (
    <section aria-label={title} className="flex flex-col gap-2 rounded-lg border border-border bg-card p-4 shadow-card">
      <h3 className="flex items-center gap-2 text-button text-ink">
        <Icon aria-hidden="true" width={16} height={16} className="text-navy" />
        {title}
      </h3>
      <div className="flex-1 text-body text-ink">{children}</div>
      {action}
    </section>
  );
}

function LinkButton({ label, onClick }: { label: string; onClick: () => void }) {
  return (
    <button type="button" onClick={onClick} className="focus-ring inline-flex items-center gap-1 self-start rounded-sm text-meta font-semibold text-blue hover:underline">
      {label}
      <ArrowRight aria-hidden="true" width={14} height={14} />
    </button>
  );
}

/** Case overview: what needs attention, where the case is, and the essentials at a glance. */
export default function OverviewTab({ c, go }: { c: CaseDetail; go: (tab: WorkspaceTab) => void }) {
  const me = useMe().data;
  const canReview = hasPermission(me, 'discrepancies:read');
  const canDocs = hasPermission(me, 'documents:read');
  const canManage = hasPermission(me, 'cases:manage');
  const submitted = c.submitted_at !== null;
  const review = usePreliminaryReview(c.id, canReview && submitted);
  const intel = useCaseIntelligence(c.id, canDocs && submitted);
  const screening = useCaseScreening(c.id, canDocs && submitted);
  const documents = useCaseDocuments(c.id, c.consent !== null);

  const loading = (canReview && submitted && review.isPending) || (canDocs && submitted && intel.isPending);
  const attention = c.status === 'CANCELLED' ? [] : buildAttention(c, review.data, intel.data, canManage, screening.data);
  const uploaded = documents.data?.filter((d) => !d.removed_at) ?? [];
  const uploadedTypes = new Set(uploaded.map((d) => d.document_type));
  const missing = c.required_evidence.filter((e) => !uploadedTypes.has(e.document_type));
  const report = review.data?.review?.latest_report ?? null;
  const overdue = c.due_date && !['READY_FOR_AUTHORITATIVE_VERIFICATION', 'PRELIMINARY_REVIEW_COMPLETED', 'CANCELLED'].includes(c.status) && c.due_date < new Date().toISOString().slice(0, 10);

  return (
    <div className="flex flex-col gap-4">
      <Block title="Requires attention" description="What a person needs to do next on this case.">
        {loading ? (
          <Skeleton lines={3} label="Checking what needs attention" />
        ) : c.status === 'CANCELLED' ? (
          <p className="text-body text-ink-secondary">This case was cancelled{c.cancellation_reason ? `: ${c.cancellation_reason}` : '.'}</p>
        ) : attention.length === 0 ? (
          <p className="flex items-center gap-2 text-body text-ink">
            <CheckCircle2 aria-hidden="true" width={18} height={18} className="text-status-ok" />
            Nothing requires attention right now.
          </p>
        ) : (
          <ul aria-label="Requires attention" className="flex flex-col gap-3">
            {attention.map((item) => (
              <AttentionCard key={item.key} item={item} go={go} />
            ))}
          </ul>
        )}
      </Block>

      <Block title="Case progress" description={c.status === 'CANCELLED' ? undefined : `Current stage: ${CASE_STATUS_LABELS[c.status]}`}>
        {c.status === 'CANCELLED' ? (
          <p className="text-body text-ink-secondary">This case was cancelled. No further steps will run.</p>
        ) : (
          <ProgressTracker steps={caseStepsWithDates(c)} current={caseStepIndex(c.status)} label="Case progress" />
        )}
      </Block>

      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <SummaryCard title="Candidate" icon={UserRound} action={<LinkButton label="Candidate details" onClick={() => go('details')} />}>
          <p className="font-semibold">{c.candidate.full_name}</p>
          <p className="break-all text-meta text-ink-secondary">{c.candidate.email}</p>
          <p className="text-meta text-ink-secondary">{[c.candidate.position, c.candidate.location].filter(Boolean).join(' · ') || '-'}</p>
        </SummaryCard>

        <SummaryCard title="Documents" icon={FileText} action={<LinkButton label="Open documents" onClick={() => go('documents')} />}>
          <p>
            <span className="text-[22px] font-bold leading-7">{uploaded.length}</span> uploaded
          </p>
          {c.consent === null ? (
            <p className="text-meta text-ink-secondary">Available after the candidate gives consent.</p>
          ) : missing.length ? (
            <p className="text-meta text-ink-secondary">Still required: {missing.map((m) => m.label).join(', ')}</p>
          ) : (
            <p className="text-meta text-ink-secondary">Every required document type is present.</p>
          )}
        </SummaryCard>

        <SummaryCard title="Preliminary outcome" icon={CheckCircle2} action={hasPermission(me, 'reports:read') ? <LinkButton label="Preliminary report" onClick={() => go('report')} /> : undefined}>
          <OutcomeBadge outcome={c.preliminary_outcome} />
          <p className="mt-2 text-meta text-ink-secondary">
            {report ? `Report v${report.version_no}: ${report.status === 'APPROVED' ? 'approved by an analyst' : 'draft, awaiting approval'}` : 'No report generated yet.'}
          </p>
          <p className="text-meta text-ink-secondary">Preliminary screening only. It is not verification.</p>
        </SummaryCard>

        <SummaryCard title="Key dates" icon={Clock}>
          <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 text-meta">
            <dt className="text-ink-secondary">Created</dt>
            <dd>{formatDate(c.created_at)}</dd>
            <dt className="text-ink-secondary">Last updated</dt>
            <dd>{formatDateTime(c.status_changed_at)}</dd>
            <dt className="text-ink-secondary">Submitted</dt>
            <dd>{formatDate(c.submitted_at)}</dd>
            <dt className="text-ink-secondary">Due</dt>
            <dd>{overdue ? <StatusBadge tone="error" label={`${formatDate(c.due_date)} (overdue)`} /> : formatDate(c.due_date)}</dd>
          </dl>
        </SummaryCard>
      </div>
    </div>
  );
}
