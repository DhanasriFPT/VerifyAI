import { FileCheck2, Printer } from 'lucide-react';
import { useState, type ReactNode } from 'react';
import { Link, useParams } from 'react-router-dom';
import {
  AIBadge,
  Alert,
  Badge,
  Button,
  Card,
  Checkbox,
  DetailList,
  EmptyState,
  ErrorState,
  LoadingState,
  Modal,
  OutcomeBadge,
  PageHeader,
  StatusBadge,
} from '../../design-system';
import { formatDateTime } from '../../lib/format';
import { linkClass } from '../../lib/linkStyles';
import { problemMessage } from '../../lib/problems';
import { useApproveReport, useGenerateReport, useReport, type Report, type ReportItem, type ReportRow, type ReportSection } from './api';
import { AutomaticReviewNotice } from './AutomaticReviewNotice';
import { AI_REVIEW_NOTICE, AiAnalysisReport } from './AiAnalysisReport';
import { CODE_LABELS, IMPACT, REVIEW_STATE, ROW_RESULT } from './presentation';

function Section({ id, title, children }: { id: string; title: string; children: ReactNode }) {
  return (
    <section aria-labelledby={id} className="break-inside-avoid rounded-lg border border-border bg-card p-6">
      <h2 id={id} className="mb-3 text-card-title text-ink">
        {title}
      </h2>
      {children}
    </section>
  );
}

function None({ text = 'None.' }: { text?: string }) {
  return <p className="text-body text-ink-secondary">{text}</p>;
}

function Rows({ rows, caption }: { rows: ReportRow[]; caption: string }) {
  if (rows.length === 0) return <None text="Nothing to compare." />;
  return (
    <ul aria-label={caption} className="flex flex-col divide-y divide-border">
      {rows.map((r, i) => {
        const res = ROW_RESULT[r.result];
        return (
          <li key={`${r.field}-${i}`} className="flex flex-wrap items-start justify-between gap-2 py-2">
            <div className="min-w-0">
              <p className="text-body font-semibold text-ink">{r.field}</p>
              <p className="text-meta text-ink-secondary">
                {r.values.map((v) => `${v.source}: ${v.value ?? 'not available'}`).join(' · ')}
              </p>
            </div>
            <StatusBadge tone={res.tone} label={res.label} />
          </li>
        );
      })}
    </ul>
  );
}

function AiText({ ai, label }: { ai: ReportSection['ai_summary']; label: string }) {
  if (!ai) return null;
  return (
    <p className="mt-2 rounded-md border border-ai-border bg-ai-bg px-3 py-2 text-body text-ink">
      <span className="mr-2 inline-flex align-middle">{ai.generated_by === 'AI' ? <AIBadge label="AI-generated" /> : <Badge>Standard wording</Badge>}</span>
      <span className="sr-only">{label}: </span>
      {ai.text}
    </p>
  );
}

function Reviews({ sections, id }: { sections: ReportSection[]; id: string }) {
  if (sections.length === 0) return <None text="No information declared or documents received in this area." />;
  return (
    <div className="flex flex-col gap-4">
      {sections.map((s, i) => (
        <div key={`${id}-${i}`}>
          <h3 className="text-body font-semibold text-ink">{s.title}</h3>
          <AiText ai={s.ai_summary} label="Summary" />
          <Rows rows={s.rows} caption={`${s.title} comparison`} />
        </div>
      ))}
    </div>
  );
}

function Items({ items, empty }: { items: ReportItem[]; empty: string }) {
  if (items.length === 0) return <None text={empty} />;
  return (
    <ol className="flex flex-col gap-3">
      {items.map((i) => {
        const state = REVIEW_STATE[i.state];
        return (
          <li key={i.id} className="rounded-md border border-border p-3">
            <div className="flex flex-wrap items-start justify-between gap-2">
              <p className="text-body font-semibold text-ink">
                {i.title} <span className="text-meta font-normal text-ink-secondary">({CODE_LABELS[i.code] ?? i.code})</span>
              </p>
              <div className="flex flex-wrap gap-2">
                <StatusBadge tone={IMPACT[i.impact].tone} label={IMPACT[i.impact].label} />
                <StatusBadge tone={state.tone} label={state.label} />
              </div>
            </div>
            <p className="mt-1 text-body text-ink">{i.finding}</p>
            <AiText ai={i.ai_explanation} label="Explanation" />
            {i.resolution && (
              <p className="mt-2 text-body text-ink">
                <span className="font-semibold">Decision: {i.resolution.label}.</span> {i.resolution.note}{' '}
                <span className="text-meta text-ink-secondary">
                  ({i.resolution.decided_by ?? 'Analyst'}, {formatDateTime(i.resolution.decided_at)})
                </span>
              </p>
            )}
            <p className="mt-1 text-meta text-ink-secondary">Evidence: {i.evidence_refs.join(', ')}</p>
          </li>
        );
      })}
    </ol>
  );
}

export function ApproveModal({ caseId, report, onClose }: { caseId: string; report: Report; onClose: () => void }) {
  const approve = useApproveReport(caseId);
  const [confirmed, setConfirmed] = useState(false);
  return (
    <Modal
      open
      onOpenChange={(o) => !o && onClose()}
      title={`Approve report version ${report.version_no}?`}
      description="Approval records the outcome on the case and hands it over for authoritative verification. It cannot be undone."
      footer={
        <>
          <Button variant="secondary" onClick={onClose}>
            Cancel
          </Button>
          <Button
            disabled={!confirmed}
            loading={approve.isPending}
            onClick={() => approve.mutate({ reportId: report.id, contentSha256: report.content_sha256 }, { onSuccess: onClose })}
          >
            Approve report
          </Button>
        </>
      }
    >
      <div className="flex flex-col gap-3">
        <div className="flex items-center gap-2">
          <span className="text-body text-ink">Outcome:</span>
          <OutcomeBadge outcome={report.outcome} />
        </div>
        <Checkbox
          label="I have reviewed this report and the evidence it references."
          description="It is based on candidate-provided information, is not authoritative background verification and is not a hiring decision."
          checked={confirmed}
          onChange={(e) => setConfirmed(e.target.checked)}
        />
        {approve.isError && <Alert tone="error">{problemMessage(approve.error)}</Alert>}
      </div>
    </Modal>
  );
}

export function PreliminaryReportPage() {
  const { caseId = '' } = useParams();
  const q = useReport(caseId);
  const generate = useGenerateReport(caseId);
  const [approving, setApproving] = useState(false);

  if (q.isPending) return <LoadingState label="Loading the preliminary report" />;
  if (q.isError) return <ErrorState description={problemMessage(q.error)} onRetry={() => void q.refetch()} />;
  const { report } = q.data;
  const back = (
    <Link to={`/cases/${caseId}`} className={`${linkClass} print:hidden`}>
      Back to case
    </Link>
  );
  const generateButton = q.data.can_generate && (
    <Button variant={report ? 'secondary' : 'primary'} loading={generate.isPending} onClick={() => generate.mutate()}>
      <FileCheck2 aria-hidden="true" width={16} height={16} />
      {report ? 'Generate new version' : 'Generate report'}
    </Button>
  );

  if (!report)
    return (
      <>
        <PageHeader title="Preliminary report" actions={back} />
        <Card>
          <EmptyState
            title="No report available"
            description={
              q.data.can_generate
                ? 'Generate the report once the discrepancies have been reviewed.'
                : 'A report is shown here once an analyst has generated and approved it.'
            }
          />
          <div className="flex justify-center">{generateButton}</div>
          {generate.isError && <Alert tone="error">{problemMessage(generate.error)}</Alert>}
        </Card>
      </>
    );

  const c = report.content;
  const approved = report.status === 'APPROVED';
  return (
    <>
      <PageHeader
        title={c.title}
        description={`${c.case.reference} · ${c.candidate.name} · version ${report.version_no}`}
        actions={
          <div className="flex flex-wrap items-center gap-3 print:hidden">
            {back}
            <Button variant="secondary" onClick={() => window.print()}>
              <Printer aria-hidden="true" width={16} height={16} />
              Print
            </Button>
            {generateButton}
            {report.can_approve && <Button onClick={() => setApproving(true)}>Approve report</Button>}
          </div>
        }
      />

      <div className="flex flex-col gap-4">
        <Alert tone="ai" title="Preliminary review only">
          <p>{AI_REVIEW_NOTICE}</p>
          <p>{c.disclaimer}</p>
        </Alert>
        {!approved && (
          <Alert tone="warning" title="Draft - not approved">
            {report.is_current
              ? q.data.open_count > 0
                ? `${q.data.open_count} discrepancy(ies) still need a decision before this report can be approved.`
                : 'This draft needs analyst approval.'
              : 'The case changed after this version was generated. Generate a new version before approving.'}
          </Alert>
        )}
        {generate.isError && <Alert tone="error">{problemMessage(generate.error)}</Alert>}

        <Card title="Summary">
          <div className="flex flex-col gap-2">
            <div className="flex flex-wrap items-center gap-3">
              <span className="text-body text-ink">Preliminary outcome:</span>
              <OutcomeBadge outcome={report.outcome} />
              <StatusBadge tone={approved ? 'ok' : 'neutral'} label={approved ? 'Approved' : 'Draft'} />
            </div>
            <p className="text-meta text-ink-secondary">
              Generated by {report.generated_by_name ?? 'VerifyAI (automatic)'} on {formatDateTime(report.created_at)}
              {approved && ` · approved by ${report.approved_by_name ?? 'analyst'} on ${formatDateTime(report.approved_at)}`}
            </p>
            {report.approval_statement && <p className="text-body text-ink">{report.approval_statement}</p>}
            <p className="text-body text-ink">
              {c.counts.discrepancies} discrepancies: {c.counts.resolved} resolved, {c.counts.follow_up} need follow-up, {c.counts.open} awaiting a decision.
            </p>
          </div>
        </Card>

        {c.automatic_review && <AutomaticReviewNotice review={c.automatic_review} />}
      {c.ai_analysis && <AiAnalysisReport analysis={c.ai_analysis} />}

        <Section id="r-candidate" title="Candidate">
          <DetailList
            items={[
              ['Name', c.candidate.name],
              ['Candidate ID', c.candidate.candidate_code],
              ['Position', c.candidate.position ?? '-'],
              ['Department', c.candidate.department ?? '-'],
            ]}
          />
        </Section>
        <Section id="r-case" title="Case">
          <DetailList
            items={[
              ['Case ID', c.case.reference],
              ['Assigned analyst', c.case.assigned_analyst ?? '-'],
              ['Assigned HR', c.case.assigned_hr ?? '-'],
              ['Submitted', formatDateTime(c.case.submitted_at, '-')],
              ['Comparison', `Run ${c.case.comparison_run} · rules ${c.case.ruleset_version}`],
            ]}
          />
        </Section>
        <Section id="r-consent" title="Consent">
          {c.consent ? (
            <DetailList
              items={[
                ['State', c.consent.state === 'GIVEN' ? 'Consent given' : 'Consent withdrawn'],
                ['Notice version', c.consent.notice_version],
                ['Given', formatDateTime(c.consent.given_at)],
                ['Withdrawn', formatDateTime(c.consent.withdrawn_at, '-')],
              ]}
            />
          ) : (
            <None text="No consent record." />
          )}
        </Section>
        <Section id="r-docs" title="Documents received">
          {c.documents_received.length === 0 ? (
            <None />
          ) : (
            <ul className="flex flex-col gap-1">
              {c.documents_received.map((d) => (
                <li key={d.ref} className="text-body text-ink">
                  <span className="font-semibold">{d.ref}</span> {d.label}: {d.filename} (version {d.version_no}, {formatDateTime(d.uploaded_at)})
                  {d.quality && ` · reading quality: ${d.quality.replace(/_/g, ' ').toLowerCase()}`}
                  {d.received_as === 'CLARIFICATION' && ' · additional evidence from a clarification'}
                </li>
              ))}
            </ul>
          )}
        </Section>
        <Section id="r-identity" title="Identity document review">
          <Reviews sections={c.identity_review} id="identity" />
        </Section>
        <Section id="r-employment" title="Employment review">
          <Reviews sections={c.employment_review} id="employment" />
        </Section>
        <Section id="r-education" title="Education review">
          <Reviews sections={c.education_review} id="education" />
        </Section>
        <Section id="r-uan" title="UAN evidence review">
          <p className="mb-2 text-meta text-ink-secondary">{c.uan_review.note}</p>
          {c.uan_review.documents.length === 0 ? <None text="No UAN/EPFO evidence was received." /> : <Rows rows={c.uan_review.rows} caption="UAN evidence comparison" />}
        </Section>
        <Section id="r-open" title="Open discrepancies">
          <Items items={c.open_discrepancies} empty="No open discrepancies." />
        </Section>
        <Section id="r-resolved" title="Resolved discrepancies">
          <Items items={c.resolved_discrepancies} empty="No resolved discrepancies." />
        </Section>
        <Section id="r-missing" title="Missing information">
          {c.missing_information.length === 0 ? (
            <None />
          ) : (
            <ul className="flex flex-col gap-1">
              {c.missing_information.map((m) => (
                <li key={m.id} className="text-body text-ink">
                  {m.finding} <span className="text-meta text-ink-secondary">({REVIEW_STATE[m.state].label})</span>
                </li>
              ))}
            </ul>
          )}
        </Section>
        <Section id="r-low" title="Low-confidence fields">
          {c.low_confidence_fields.length === 0 ? (
            <None />
          ) : (
            <ul className="flex flex-col gap-1">
              {c.low_confidence_fields.map((f, i) => (
                <li key={`${f.document_ref}-${f.field}-${i}`} className="text-body text-ink">
                  {f.document_ref} · {f.field}: read with {Math.round(f.confidence * 100)}% confidence · {f.review_status.replace(/_/g, ' ').toLowerCase()}
                </li>
              ))}
            </ul>
          )}
        </Section>
        <Section id="r-human" title="Human-verification requirements">
          <ul className="list-inside list-disc text-body text-ink">
            {c.human_verification_requirements.map((r) => (
              <li key={r}>{r}</li>
            ))}
          </ul>
        </Section>
        {c.clarifications.length > 0 && (
          <Section id="r-clarifications" title="Clarifications">
            <ol className="flex flex-col gap-2">
              {c.clarifications.map((cl, i) => (
                <li key={`${cl.requested_at}-${i}`} className="text-body text-ink">
                  <p>
                    <span className="font-semibold">Asked {formatDateTime(cl.requested_at)}:</span> {cl.message}
                  </p>
                  <p>
                    <span className="font-semibold">Response:</span> {cl.response ?? 'No response yet.'}
                    {cl.attachments.length > 0 && ` (additional evidence: ${cl.attachments.filter(Boolean).join(', ')})`}
                  </p>
                </li>
              ))}
            </ol>
          </Section>
        )}
        <Section id="r-evidence" title="Evidence references">
          {c.evidence_references.length === 0 ? (
            <None />
          ) : (
            <ol className="flex flex-col gap-1">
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
          )}
        </Section>
        <p className="text-meta text-ink-secondary">{c.ai_disclosure}</p>
        <Alert tone="ai" title="Preliminary review only">
          {c.disclaimer}
        </Alert>
      </div>
      {approving && <ApproveModal caseId={caseId} report={report} onClose={() => setApproving(false)} />}
    </>
  );
}
