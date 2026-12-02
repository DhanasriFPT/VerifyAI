import { Plus } from 'lucide-react';
import type { ReactNode } from 'react';
import { Link, useParams } from 'react-router-dom';
import {
  Card,
  DataTable,
  DetailList,
  EmptyState,
  ErrorState,
  LoadingState,
  OutcomeBadge,
  PageHeader,
} from '../../design-system';
import { formatDate } from '../../lib/format';
import { linkClass, primaryLinkButton } from '../../lib/linkStyles';
import { problemMessage } from '../../lib/problems';
import { CaseStatusBadge } from '../cases/CaseStatusBadge';
import { useCandidate } from './api';

export function CandidateDetailPage() {
  const { candidateId } = useParams();
  const candidate = useCandidate(candidateId);

  if (candidate.isPending) return <LoadingState label="Loading candidate" />;
  if (candidate.isError)
    return <ErrorState title="Candidate unavailable" description={problemMessage(candidate.error)} onRetry={() => void candidate.refetch()} />;

  const c = candidate.data;
  return (
    <>
      <PageHeader
        title={c.full_name}
        description={`Candidate ${c.candidate_code}`}
        actions={
          c.can_manage && (
            <Link to={`/cases/new?candidateId=${c.id}`} className={primaryLinkButton}>
              <Plus aria-hidden="true" width={16} height={16} />
              Create BGV case
            </Link>
          )
        }
      />
      <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr),minmax(0,1.4fr)]">
        <Card title="Candidate details">
          <DetailList
            items={[
              ['Candidate ID', c.candidate_code],
              ['Name', c.full_name],
              ['Email', <span className="break-all">{c.email}</span>],
              ['Phone', c.phone ?? '-'],
              ['Position', c.position ?? '-'],
              ['Department', c.department ?? '-'],
              ['Location', c.location ?? '-'],
              ['Expected joining', formatDate(c.expected_joining_date)],
              ['Created', formatDate(c.created_at)],
              ...(c.external_links ?? []).map(
                (x): [string, ReactNode] => [
                  'Zoho People',
                  <span>
                    Employee {x.external_employee_id}
                    <span className="block text-meta text-ink-secondary">
                      {x.link_method === 'LINKED_BY_EMAIL' ? 'Linked by email' : 'Imported'}, last synced {formatDate(x.last_synced_at)}
                    </span>
                  </span>,
                ],
              ),
            ]}
          />
        </Card>
        <Card title="Preliminary BGV cases">
          {c.cases.length === 0 ? (
            <EmptyState title="No cases yet" description="Create a BGV case to select evidence and invite the candidate." />
          ) : (
            <DataTable
              caption={`Cases for ${c.full_name}`}
              rows={c.cases}
              rowKey={(k) => k.id}
              columns={[
                {
                  key: 'ref',
                  header: 'Case ID',
                  render: (k) => (
                    <Link to={`/cases/${k.id}`} className={linkClass}>
                      {k.case_reference}
                    </Link>
                  ),
                },
                { key: 'status', header: 'Status', render: (k) => <CaseStatusBadge status={k.status} /> },
                { key: 'outcome', header: 'Preliminary status', render: (k) => <OutcomeBadge outcome={k.preliminary_outcome} /> },
                { key: 'due', header: 'Due', render: (k) => formatDate(k.due_date) },
              ]}
            />
          )}
        </Card>
      </div>
    </>
  );
}
