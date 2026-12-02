import { Link } from 'react-router-dom';
import { Alert, DetailList, ErrorState, LoadingState, StatusBadge } from '../../../design-system';
import { formatDate, formatDateTime } from '../../../lib/format';
import { linkClass } from '../../../lib/linkStyles';
import { hasPermission, useMe } from '../../auth/useAuth';
import { useCaseActivity, useCaseOptions, useCaseSubmission, type CaseDetail } from '../api';
import { CaseStatusBadge } from '../CaseStatusBadge';
import { AREA_LABELS, INVITATION_LABELS } from '../presentation';
import { CandidateLinkCard } from './CandidateLinkCard';
import { deliveryLabel } from './invitation';
import { Block } from './shared';
import { ZohoStatusPanel } from './ZohoStatusPanel';

const REVIEW_LABELS: Record<string, string> = {
  IDENTITY: 'Identity Document Review',
  EMPLOYMENT: 'Employment Review',
  EDUCATION: 'Education Review',
  UAN: 'UAN Evidence Review',
};

function CandidateProvided({ caseId }: { caseId: string }) {
  const submission = useCaseSubmission(caseId, true);
  if (submission.isPending) return <LoadingState compact label="Loading candidate information" />;
  if (submission.isError) return <ErrorState onRetry={() => void submission.refetch()} />;
  const s = submission.data;
  const review = s.record_review;
  return (
    <div className="grid gap-6 lg:grid-cols-3">
      {review && (
        <Alert tone={review.confirmed ? 'info' : 'warning'} className="lg:col-span-3">
          {review.confirmed ? (
            <>The candidate confirmed the details HR has on file ({formatDate(review.reviewed_at)}).</>
          ) : (
            <>
              <span className="font-semibold">The candidate says the details HR has on file need correcting</span> ({formatDate(review.reviewed_at)}): “
              {review.note}”. Correct the candidate record, or the record in Zoho People and then import the employee again.
            </>
          )}
        </Alert>
      )}
      <div>
        <h3 className="mb-2 text-button text-ink">Personal information</h3>
        {s.profile ? (
          <DetailList
            items={[
              ['Name', s.profile.full_name],
              ['Date of birth', formatDate(s.profile.date_of_birth)],
              ['Phone', s.profile.phone],
              ['City', `${s.profile.city}, ${s.profile.state}`],
              ['UAN', s.profile.uan_masked ?? '-'],
            ]}
          />
        ) : (
          <p className="text-body text-ink-secondary">Not provided yet.</p>
        )}
      </div>
      <div>
        <h3 className="mb-2 text-button text-ink">Employment</h3>
        {s.employments.length === 0 ? (
          <p className="text-body text-ink-secondary">None provided.</p>
        ) : (
          <ul aria-label="Employment history" className="flex flex-col gap-2">
            {s.employments.map((e) => (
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
        <h3 className="mb-2 text-button text-ink">Education</h3>
        {s.educations.length === 0 ? (
          <p className="text-body text-ink-secondary">None provided.</p>
        ) : (
          <ul aria-label="Education history" className="flex flex-col gap-2">
            {s.educations.map((e) => (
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
  );
}

/** Administrative information about the case, candidate, consent and requirements. */
export default function DetailsTab({ c }: { c: CaseDetail }) {
  const me = useMe().data;
  const activity = useCaseActivity(c.id);
  const options = useCaseOptions(c.allowed_actions.some((a) => a === 'invite' || a === 'resend_invitation'));
  const createdBy = activity.data?.find((a) => a.action === 'case.created')?.actor_name;
  const areas = Object.entries(AREA_LABELS)
    .map(([area, label]) => ({ area, label, items: c.required_evidence.filter((e) => e.area === area) }))
    .filter((g) => g.items.length > 0);

  return (
    <div className="grid gap-4 lg:grid-cols-2">
      <Block title="Case information">
        <DetailList
          items={[
            ['Case ID', c.case_reference],
            ['Case status', <CaseStatusBadge status={c.status} />],
            ['Created', formatDateTime(c.created_at)],
            ['Due date', formatDate(c.due_date)],
            ['Created by', activity.isPending ? 'Loading…' : (createdBy ?? '-')],
            ['Assigned HR', c.assigned_hr?.full_name ?? 'Unassigned'],
            ['Assigned BGV Analyst', c.assigned_analyst?.full_name ?? 'Unassigned'],
            ...(c.cancellation_reason ? ([['Cancellation reason', c.cancellation_reason]] as Array<[string, string]>) : []),
          ]}
        />
      </Block>

      <Block title="Candidate information">
        <DetailList
          items={[
            ['Name', <Link to={`/candidates/${c.candidate.id}`} className={linkClass}>{c.candidate.full_name}</Link>],
            ['Candidate ID', c.candidate.candidate_code],
            ['Email', <span className="break-all">{c.candidate.email}</span>],
            ['Phone', c.candidate.phone ?? '-'],
            ['Position', c.candidate.position ?? '-'],
            ['Department', c.candidate.department ?? '-'],
            ['Location', c.candidate.location ?? '-'],
            ['Expected joining', formatDate(c.candidate.expected_joining_date)],
            ...(c.candidate.zoho_employee_id ? ([['Zoho People employee', c.candidate.zoho_employee_id]] as Array<[string, string]>) : []),
          ]}
        />
      </Block>

      <Block title="Consent">
        {c.consent === null ? (
          <p className="text-body text-ink-secondary">Consent not given yet.</p>
        ) : (
          <DetailList
            items={[
              [
                'Consent status',
                c.consent.state === 'GIVEN' ? <StatusBadge tone="ok" label="Consent given" /> : <StatusBadge tone="review" label="Consent withdrawn" />,
              ],
              ['Consent version', c.consent.notice_version],
              ['Consent date', formatDateTime(c.consent.given_at)],
              ['Purpose', c.consent.purpose],
              ['Withdrawn', formatDateTime(c.consent.withdrawn_at, '-')],
              ['Information completed', formatDateTime(c.information_completed_at, '-')],
              ['Submitted', formatDateTime(c.submitted_at, '-')],
            ]}
          />
        )}
      </Block>

      <Block title="Review requirements" description="What the candidate is asked to provide, by review area.">
        {areas.length === 0 ? (
          <p className="text-body text-ink-secondary">No evidence selected.</p>
        ) : (
          <ul className="flex flex-col gap-3">
            {areas.map((g) => (
              <li key={g.area}>
                <p className="text-button text-ink">{REVIEW_LABELS[g.area] ?? g.label}</p>
                <p className="text-body text-ink-secondary">{g.items.map((e) => e.label).join(', ')}</p>
              </li>
            ))}
          </ul>
        )}
      </Block>

      {hasPermission(me, 'cases:manage') && <CandidateLinkCard caseId={c.id} />}

      {hasPermission(me, 'integrations:sync') && c.candidate.zoho_employee_id && <ZohoStatusPanel caseId={c.id} />}

      <Block title="Invitation" className="lg:col-span-2">
        {options.data?.email_mode === 'DEVELOPMENT' && (
          <p className="mb-3 text-meta text-ink-secondary">
            <strong className="text-ink">Email mode: DEVELOPMENT.</strong> Invitation emails are saved to the local development
            mailbox and are not delivered to candidates.
          </p>
        )}
        <DetailList
          items={[
            [
              'State',
              <StatusBadge
                tone={
                  c.invitation.state === 'SEND_FAILED'
                    ? 'error'
                    : c.invitation.state === 'SENT' || c.invitation.state === 'ACCEPTED'
                      ? 'incomplete'
                      : 'neutral'
                }
                label={INVITATION_LABELS[c.invitation.state]}
              />,
            ],
            ['Sent to', c.invitation.sent_to ?? '-'],
            ['Delivery', deliveryLabel(c.invitation)],
            ['Sent', formatDateTime(c.invitation.sent_at, '-')],
            ['Expires', formatDateTime(c.invitation.expires_at, '-')],
          ]}
        />
      </Block>

      {hasPermission(me, 'documents:read') && c.consent !== null && (
        <Block title="Candidate-provided information" className="lg:col-span-2">
          <CandidateProvided caseId={c.id} />
        </Block>
      )}
    </div>
  );
}
