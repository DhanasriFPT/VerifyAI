import { ExternalLink, FileCheck2, MessageSquare, ShieldCheck, Table2 } from 'lucide-react';
import { useState } from 'react';
import { Link } from 'react-router-dom';
import {
  AIBadge,
  Alert,
  Button,
  EmptyState,
  ErrorState,
  OutcomeBadge,
  PRELIMINARY_STATUS_PRESENTATION,
  StatusBadge,
  type PreliminaryOutcome,
  type StatusTone,
} from '../../../design-system';
import { formatDateTime } from '../../../lib/format';
import { linkClass, secondaryLinkButton } from '../../../lib/linkStyles';
import { problemMessage } from '../../../lib/problems';
import { hasPermission, useMe } from '../../auth/useAuth';
import {
  useGenerateReport,
  usePreliminaryReview,
  useReport,
  type ReportContent,
  type ReportRow,
  type RowResult,
} from '../../discrepancies/api';
import { AutomaticReviewNotice } from '../../discrepancies/AutomaticReviewNotice';
import { AI_REVIEW_NOTICE, AiAnalysisReport } from '../../discrepancies/AiAnalysisReport';
import { ApproveModal } from '../../discrepancies/PreliminaryReportPage';
import { CODE_LABELS, REVIEW_STATE } from '../../discrepancies/presentation';
import { ClarificationModal } from '../../discrepancies/ReviewModals';
import type { CaseDetail } from '../api';
import { Block, TabSkeleton } from './shared';
import { REPORT_DISCLAIMER, type WorkspaceTab } from './tabs';

/** Worst row result in an area: INCOMPLETE > REVIEW_REQUIRED > NO_MISMATCH_DETECTED. */
function areaResult(rows: ReportRow[]): PreliminaryOutcome | null {
  const results = new Set<RowResult>(rows.map((r) => r.result));
  if (results.has('INCOMPLETE')) return 'INCOMPLETE';
  if (results.has('REVIEW_REQUIRED')) return 'REVIEW_REQUIRED';
  if (results.has('NO_MISMATCH_DETECTED')) return 'NO_MISMATCH_DETECTED';
  return null;
}

function AreaCard({ title, outcome, note }: { title: string; outcome: PreliminaryOutcome | null; note?: string }) {
  const tone: StatusTone = outcome ? PRELIMINARY_STATUS_PRESENTATION[outcome].tone : 'neutral';
  const accent = { ok: 'border-l-status-ok', review: 'border-l-status-review', incomplete: 'border-l-status-incomplete' }[
    tone as 'ok' | 'review' | 'incomplete'
  ];
  return (
    <div className={`rounded-lg border border-l-4 border-border bg-card p-4 shadow-card ${accent ?? 'border-l-border'}`}>
      <h3 className="text-button text-ink">{title}</h3>
      <div className="mt-2">
        {outcome ? <OutcomeBadge outcome={outcome} /> : <StatusBadge tone="neutral" label="Not part of this review" />}
      </div>
      {note && <p className="mt-2 text-meta text-ink-secondary">{note}</p>}
    </div>
  );
}

function List({ items, empty }: { items: React.ReactNode[]; empty: string }) {
  if (items.length === 0) return <p className="text-body text-ink-secondary">{empty}</p>;
  return <ul className="flex flex-col gap-2">{items}</ul>;
}

function ReportBody({ content: c }: { content: ReportContent }) {
  const flat = (sections: ReportContent['identity_review']) => sections.flatMap((s) => s.rows);
  return (
    <>
      {c.automatic_review && <AutomaticReviewNotice review={c.automatic_review} />}
      {c.ai_analysis && <AiAnalysisReport analysis={c.ai_analysis} />}
      <section aria-label="Summary by verification area" className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        <AreaCard title="Identity" outcome={areaResult(flat(c.identity_review))} />
        <AreaCard title="Employment" outcome={areaResult(flat(c.employment_review))} />
        <AreaCard title="Education" outcome={areaResult(flat(c.education_review))} />
        <AreaCard
          title="UAN/EPFO Evidence"
          outcome={c.uan_review.documents.length ? areaResult(c.uan_review.rows) : null}
          note="Candidate-provided evidence reviewed; not checked with EPFO."
        />
      </section>

      <Block
        title="Key findings"
        description={
          c.open_discrepancies.length === 0
            ? 'No items currently require review.'
            : `${c.open_discrepancies.length} item${c.open_discrepancies.length === 1 ? '' : 's'} require${c.open_discrepancies.length === 1 ? 's' : ''} review`
        }
      >
        <List
          empty="Every finding has a recorded analyst decision."
          items={c.open_discrepancies.map((d, i) => (
            <li key={d.id} className="flex flex-wrap items-start justify-between gap-2 rounded-md border border-border px-3 py-2">
              <p className="text-body text-ink">
                <span className="font-semibold">
                  {i + 1}. {d.title}
                </span>{' '}
                <span className="text-meta text-ink-secondary">({CODE_LABELS[d.code] ?? d.code})</span>
                <span className="block text-ink-secondary">{d.finding}</span>
              </p>
              <StatusBadge tone={REVIEW_STATE[d.state].tone} label={REVIEW_STATE[d.state].label} />
            </li>
          ))}
        />
      </Block>

      <div className="grid gap-4 lg:grid-cols-2">
        <Block title="Missing information">
          <List
            empty="Nothing reported missing."
            items={c.missing_information.map((m) => (
              <li key={m.id} className="text-body text-ink">
                {m.finding} <span className="text-meta text-ink-secondary">({REVIEW_STATE[m.state].label})</span>
              </li>
            ))}
          />
        </Block>
        <Block title="Low-confidence fields">
          <List
            empty="No low-confidence fields."
            items={c.low_confidence_fields.map((f, i) => (
              <li key={`${f.document_ref}-${f.field}-${i}`} className="text-body text-ink">
                {f.document_ref} · {f.field}: read with {Math.round(f.confidence * 100)}% confidence ·{' '}
                {f.review_status.replace(/_/g, ' ').toLowerCase()}
              </li>
            ))}
          />
        </Block>
      </div>

      <Block title="Human verification required">
        <ul className="list-inside list-disc text-body text-ink">
          {c.human_verification_requirements.map((r) => (
            <li key={r}>{r}</li>
          ))}
        </ul>
      </Block>

      <Block title="Evidence references" description={`${c.evidence_references.length} reference(s) to candidate-provided values and documents.`}>
        {c.evidence_references.length === 0 ? (
          <p className="text-body text-ink-secondary">None.</p>
        ) : (
          <details>
            <summary className="focus-ring cursor-pointer rounded-sm text-button text-blue">Show evidence references</summary>
            <ol className="mt-2 flex flex-col gap-1">
              {c.evidence_references.map((e) => (
                <li key={e.ref} className="text-body text-ink">
                  <span className="font-semibold">{e.ref}</span> {e.label}
                  {e.value && `: ${e.value}`}
                  {e.document_ref && ` · ${e.document_ref}`}
                  {e.page !== null && `, page ${e.page}`}
                  {e.source_text && ` · source text "${e.source_text}"`}
                </li>
              ))}
            </ol>
          </details>
        )}
      </Block>
    </>
  );
}

/** The primary tab: the AI-assisted preliminary report (HR sees approved reports only). */
export default function ReportTab({ c, go }: { c: CaseDetail; go: (tab: WorkspaceTab) => void }) {
  const me = useMe().data;
  const q = useReport(c.id);
  const canReview = hasPermission(me, 'reviews:manage');
  const canSeeMatrix = hasPermission(me, 'discrepancies:read');
  const review = usePreliminaryReview(c.id, canReview && c.submitted_at !== null);
  const generate = useGenerateReport(c.id);
  const [dialog, setDialog] = useState<'approve' | 'clarify' | null>(null);

  if (q.isPending) return <TabSkeleton label="Loading the preliminary report" />;
  if (q.isError) return <ErrorState description={problemMessage(q.error)} onRetry={() => void q.refetch()} />;

  const report = q.data.report;
  const workspace = review.data?.review;
  const run = review.data?.run;
  const unresolved =
    run && workspace
      ? run.discrepancies.filter((d) => workspace.discrepancies.find((r) => r.discrepancy_id === d.id)?.state !== 'RESOLVED')
      : [];
  const canClarify = Boolean(workspace?.can_act && unresolved.length > 0);
  const generateButton = q.data.can_generate && (
    <Button variant={report ? 'secondary' : 'primary'} loading={generate.isPending} onClick={() => generate.mutate()}>
      <FileCheck2 aria-hidden="true" width={16} height={16} />
      {report ? 'Generate new version' : 'Generate report'}
    </Button>
  );

  const actions = (
    <div className="flex flex-wrap gap-2">
      {canSeeMatrix && (
        <Button variant="secondary" onClick={() => go('evidence')}>
          <Table2 aria-hidden="true" width={16} height={16} />
          View Evidence Matrix
        </Button>
      )}
      {canClarify && (
        <Button variant="secondary" onClick={() => setDialog('clarify')}>
          <MessageSquare aria-hidden="true" width={16} height={16} />
          Request Clarification
        </Button>
      )}
      {report?.can_approve && (
        <Button onClick={() => setDialog('approve')}>
          <ShieldCheck aria-hidden="true" width={16} height={16} />
          Send for Human Verification
        </Button>
      )}
      {report && (
        <Link to={`/cases/${c.id}/report`} className={secondaryLinkButton}>
          <ExternalLink aria-hidden="true" width={16} height={16} />
          Export Preliminary Report
        </Link>
      )}
      {generateButton}
    </div>
  );

  return (
    <div className="flex flex-col gap-4">
      <section
        aria-labelledby="report-title"
        className="rounded-lg border-2 border-ai-border bg-card p-5 shadow-card"
      >
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <div className="flex flex-wrap items-center gap-2">
              <AIBadge label="AI-assisted preliminary review" />
              {report && (
                <StatusBadge
                  tone={report.status === 'APPROVED' ? 'ok' : 'neutral'}
                  label={report.status === 'APPROVED' ? `Approved · version ${report.version_no}` : `Draft · version ${report.version_no}`}
                />
              )}
            </div>
            <h2 id="report-title" className="mt-2 text-section text-ink">
              AI-Assisted Preliminary BGV Report
            </h2>
            {report && (
              <p className="mt-1 text-meta text-ink-secondary">
                Generated by {report.generated_by_name ?? 'VerifyAI (automatic)'} on {formatDateTime(report.created_at)}
                {report.approved_at && ` · approved by ${report.approved_by_name ?? 'analyst'} on ${formatDateTime(report.approved_at)}`}
              </p>
            )}
          </div>
          {report && (
            <div className="text-right">
              <p className="text-meta text-ink-secondary">Overall status</p>
              <div className="mt-1 [&>span]:px-3 [&>span]:py-1.5 [&>span]:text-button">
                <OutcomeBadge outcome={report.outcome} />
              </div>
            </div>
          )}
        </div>
        <div className="mt-4">{actions}</div>
        {generate.isError && (
          <Alert tone="error" className="mt-3">
            {problemMessage(generate.error)}
          </Alert>
        )}
      </section>

      {report && report.status !== 'APPROVED' && (
        <Alert tone="warning" title="Draft - not approved">
          {report.is_current
            ? q.data.open_count > 0
              ? `${q.data.open_count} discrepancy(ies) still need a decision before this report can be approved.`
              : 'This draft needs analyst approval.'
            : 'The case changed after this version was generated. Generate a new version before approving.'}
        </Alert>
      )}

      {report ? (
        <ReportBody content={report.content} />
      ) : (
        <Block title="No report yet">
          <EmptyState
            title={q.data.can_generate ? 'The report has not been generated yet' : 'No approved report yet'}
            description={
              q.data.can_generate
                ? 'Review the discrepancies, then generate the report.'
                : c.submitted_at
                  ? 'The report appears here once an analyst has generated and approved it.'
                  : 'The candidate has not submitted their information and documents yet.'
            }
          />
          {canSeeMatrix && run && (
            <p className="text-center text-body">
              <button type="button" className={linkClass} onClick={() => go('discrepancies')}>
                Review the {run.discrepancies.length} discrepancies
              </button>
            </p>
          )}
        </Block>
      )}

      <Alert tone="ai" title="Report disclaimer">
        <p>{AI_REVIEW_NOTICE}</p>
        <p>{REPORT_DISCLAIMER}</p>
      </Alert>

      {dialog === 'approve' && report && <ApproveModal caseId={c.id} report={report} onClose={() => setDialog(null)} />}
      {dialog === 'clarify' && <ClarificationModal caseId={c.id} discrepancies={unresolved} onClose={() => setDialog(null)} />}
    </div>
  );
}
