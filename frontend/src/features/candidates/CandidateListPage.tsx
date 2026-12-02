import { Download, Plus, Search } from 'lucide-react';
import { useState } from 'react';
import { Link } from 'react-router-dom';
import { Card, DataTable, EmptyState, ErrorState, LoadingState, PageHeader } from '../../design-system';
import { formatDate } from '../../lib/format';
import { linkClass, primaryLinkButton, secondaryLinkButton } from '../../lib/linkStyles';
import { hasPermission, useMe } from '../auth/useAuth';
import { CaseStatusBadge } from '../cases/CaseStatusBadge';
import { useCandidates } from './api';

export function CandidateListPage() {
  const me = useMe().data;
  const [query, setQuery] = useState('');
  const [submitted, setSubmitted] = useState('');
  const candidates = useCandidates(submitted);

  return (
    <>
      <PageHeader
        title="Candidates"
        description="Candidate records and their preliminary BGV cases."
        actions={
          <div className="flex flex-wrap gap-2">
            {hasPermission(me, 'candidates:import') && (
              <Link to="/candidates/import-zoho" className={secondaryLinkButton}>
                <Download aria-hidden="true" width={16} height={16} />
                Import from Zoho
              </Link>
            )}
            {hasPermission(me, 'candidates:manage') && (
              <Link to="/candidates/new" className={primaryLinkButton}>
                <Plus aria-hidden="true" width={16} height={16} />
                Create candidate
              </Link>
            )}
          </div>
        }
      />
      <Card>
        <form
          role="search"
          className="mb-4 flex max-w-md gap-2"
          onSubmit={(e) => {
            e.preventDefault();
            setSubmitted(query.trim());
          }}
        >
          <label htmlFor="candidate-search" className="sr-only">
            Search candidates
          </label>
          <input
            id="candidate-search"
            type="search"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Name, email or candidate ID"
            className="focus-ring h-10 flex-1 rounded-md border border-border-input bg-card px-3 text-body"
          />
          <button
            type="submit"
            className="focus-ring inline-flex h-10 items-center gap-2 rounded-md border border-border-input px-3 text-button hover:bg-canvas"
          >
            <Search aria-hidden="true" width={16} height={16} />
            Search
          </button>
        </form>
        {candidates.isPending && <LoadingState compact label="Loading candidates" />}
        {candidates.isError && <ErrorState onRetry={() => void candidates.refetch()} />}
        {candidates.isSuccess && candidates.data.items.length === 0 && (
          <EmptyState
            title={submitted ? 'No candidates match your search' : 'No candidates yet'}
            description={submitted ? 'Try a different name, email or candidate ID.' : 'Create a candidate to start a preliminary BGV case.'}
          />
        )}
        {candidates.isSuccess && candidates.data.items.length > 0 && (
          <DataTable
            caption="Candidates"
            rows={candidates.data.items}
            rowKey={(c) => c.id}
            columns={[
              { key: 'code', nowrap: true, header: 'Candidate ID', render: (c) => c.candidate_code },
              {
                key: 'name',
                header: 'Name',
                render: (c) => (
                  <Link to={`/candidates/${c.id}`} className={linkClass}>
                    {c.full_name}
                  </Link>
                ),
              },
              { key: 'email', header: 'Email', className: 'min-w-[14rem] px-3 py-3 align-middle', render: (c) => <span className="[overflow-wrap:anywhere]">{c.email}</span> },
              { key: 'position', header: 'Position', render: (c) => c.position ?? '-' },
              {
                key: 'zoho',
                nowrap: true,
                header: 'Zoho ID',
                render: (c) =>
                  c.zoho ? (
                    <span>
                      {c.zoho.external_employee_id}
                      <span className="block text-meta text-ink-secondary">Synced {formatDate(c.zoho.last_synced_at)}</span>
                    </span>
                  ) : (
                    <span className="text-ink-secondary">-</span>
                  ),
              },
              {
                key: 'status', nowrap: true,
                header: 'Latest case',
                render: (c) => (c.latest_case_status ? <CaseStatusBadge status={c.latest_case_status} /> : 'No case yet'),
              },
              { key: 'created', nowrap: true, header: 'Created', render: (c) => formatDate(c.created_at) },
            ]}
          />
        )}
      </Card>
    </>
  );
}
