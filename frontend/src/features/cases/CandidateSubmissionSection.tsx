import { Download } from 'lucide-react';
import { Card, DetailList, EmptyState, ErrorState, LoadingState, StatusBadge, formatBytes } from '../../design-system';
import { formatDate, formatDateTime } from '../../lib/format';
import { linkClass } from '../../lib/linkStyles';
import { hasPermission, useMe } from '../auth/useAuth';
import { PreliminaryReviewCard } from '../discrepancies/PreliminaryReviewCard';
import { ReportCard } from '../discrepancies/ReportCard';
import { DocumentIntelligenceCard } from '../review/DocumentIntelligenceCard';
import { documentContentUrl, useCaseDocuments, useCaseSubmission, type CaseDetail } from './api';

/** Consent state, candidate-provided information and documents for staff (read-only). */
export function CandidateSubmissionSection({ c }: { c: CaseDetail }) {
  const me = useMe().data;
  const canReadDocuments = hasPermission(me, 'documents:read');
  const canReadDiscrepancies = hasPermission(me, 'discrepancies:read');
  const canReadReports = hasPermission(me, 'reports:read');
  const started = c.consent !== null;
  const documents = useCaseDocuments(c.id, started);
  const submission = useCaseSubmission(c.id, started && canReadDocuments);

  return (
    <>
      <Card title="Candidate consent" description="Collection and preliminary processing require active consent.">
        {c.consent === null ? (
          <EmptyState title="Consent not given yet" description="The candidate has not consented to the notice." />
        ) : (
          <DetailList
            items={[
              [
                'State',
                c.consent.state === 'GIVEN' ? (
                  <StatusBadge tone="ok" label="Consent given" />
                ) : (
                  <StatusBadge tone="review" label="Consent withdrawn" />
                ),
              ],
              ['Given', formatDateTime(c.consent.given_at)],
              ['Withdrawn', formatDateTime(c.consent.withdrawn_at, '-')],
              ['Notice version', c.consent.notice_version],
              ['Information completed', formatDateTime(c.information_completed_at, '-')],
              ['Submitted', formatDateTime(c.submitted_at, '-')],
            ]}
          />
        )}
      </Card>

      <Card title="Candidate documents" description="Original files are kept; replacements are stored as new versions.">
        {!started && <EmptyState title="No documents yet" />}
        {started && documents.isPending && <LoadingState compact label="Loading documents" />}
        {documents.isError && <ErrorState onRetry={() => void documents.refetch()} />}
        {documents.isSuccess &&
          (documents.data.length === 0 ? (
            <EmptyState title="No documents uploaded yet" />
          ) : (
            <ul aria-label="Candidate documents" className="flex flex-col divide-y divide-border">
              {documents.data.map((d) => (
                <li key={d.id} className="flex flex-wrap items-center justify-between gap-2 py-2">
                  <div className="min-w-0">
                    <p className="text-body text-ink">
                      <span className="font-semibold">{d.label}</span>
                      {d.removed_at && <span className="text-ink-secondary"> (removed by candidate)</span>}
                    </p>
                    <p className="truncate text-meta text-ink-secondary">
                      {d.current_version.original_filename} · {formatBytes(d.current_version.size_bytes)} · Version{' '}
                      {d.current_version.version_no} · {formatDateTime(d.current_version.uploaded_at)}
                    </p>
                  </div>
                  {canReadDocuments && (
                    <a href={documentContentUrl(c.id, d)} className={`${linkClass} inline-flex items-center gap-1 text-meta`}>
                      <Download aria-hidden="true" width={14} height={14} />
                      Download<span className="sr-only"> {d.label}, version {d.current_version.version_no}</span>
                    </a>
                  )}
                </li>
              ))}
            </ul>
          ))}
      </Card>

      {canReadDiscrepancies && c.submitted_at && <PreliminaryReviewCard caseId={c.id} caseStatus={c.status} />}

      {canReadReports && c.submitted_at && <ReportCard caseId={c.id} />}

      {canReadDocuments && c.submitted_at && <DocumentIntelligenceCard caseId={c.id} enabled />}

      {canReadDocuments && started && (
        <Card title="Candidate-provided information" className="lg:col-span-2">
          {submission.isPending && <LoadingState compact label="Loading candidate information" />}
          {submission.isError && <ErrorState onRetry={() => void submission.refetch()} />}
          {submission.isSuccess && (
            <div className="grid gap-6 lg:grid-cols-3">
              <div>
                <h3 className="mb-2 text-body font-semibold text-ink">Personal information</h3>
                {submission.data.profile ? (
                  <DetailList
                    items={[
                      ['Name', submission.data.profile.full_name],
                      ['Date of birth', formatDate(submission.data.profile.date_of_birth)],
                      ['Phone', submission.data.profile.phone],
                      ['City', `${submission.data.profile.city}, ${submission.data.profile.state}`],
                      ['UAN', submission.data.profile.uan_masked ?? '-'],
                    ]}
                  />
                ) : (
                  <p className="text-body text-ink-secondary">Not provided yet.</p>
                )}
              </div>
              <div>
                <h3 className="mb-2 text-body font-semibold text-ink">Employment</h3>
                {submission.data.employments.length === 0 ? (
                  <p className="text-body text-ink-secondary">None provided.</p>
                ) : (
                  <ul aria-label="Employment history" className="flex flex-col gap-2">
                    {submission.data.employments.map((e) => (
                      <li key={e.id} className="text-body text-ink">
                        <span className="font-semibold">{e.employer_name}</span> - {e.designation}
                        <span className="block text-meta text-ink-secondary">
                          {formatDate(e.start_date)} to {e.end_date ? formatDate(e.end_date) : 'present'}
                          {e.employee_id ? ` · ID ${e.employee_id}` : ''}
                        </span>
                      </li>
                    ))}
                  </ul>
                )}
              </div>
              <div>
                <h3 className="mb-2 text-body font-semibold text-ink">Education</h3>
                {submission.data.educations.length === 0 ? (
                  <p className="text-body text-ink-secondary">None provided.</p>
                ) : (
                  <ul aria-label="Education history" className="flex flex-col gap-2">
                    {submission.data.educations.map((e) => (
                      <li key={e.id} className="text-body text-ink">
                        <span className="font-semibold">{e.degree}</span>
                        {e.specialization ? ` (${e.specialization})` : ''}
                        <span className="block text-meta text-ink-secondary">
                          {e.institution} · {e.graduation_year}
                        </span>
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            </div>
          )}
        </Card>
      )}
    </>
  );
}
