import { Plus, Search } from 'lucide-react';
import { useState } from 'react';
import { Link } from 'react-router-dom';
import {
  Card,
  DataTable,
  EmptyState,
  ErrorState,
  LoadingState,
  OutcomeBadge,
  PageHeader,
  Select,
} from '../../design-system';
import { formatDate } from '../../lib/format';
import { linkClass, primaryLinkButton } from '../../lib/linkStyles';
import { hasPermission, useMe } from '../auth/useAuth';
import { useCases } from './api';
import { CASE_STATUS_LABELS, type CaseStatus } from './caseStatus';
import { CaseStatusBadge } from './CaseStatusBadge';

const STATUS_OPTIONS = (Object.keys(CASE_STATUS_LABELS) as CaseStatus[]).map((s) => ({
  value: s,
  label: CASE_STATUS_LABELS[s],
}));

export function CaseListPage() {
  const me = useMe().data;
  const [status, setStatus] = useState('');
  const [query, setQuery] = useState('');
  const [q, setQ] = useState('');
  const cases = useCases({ status, q });

  return (
    <>
      <PageHeader
        title="BGV Cases"
        description="Preliminary background verification cases in your organization."
        actions={
          hasPermission(me, 'cases:manage') && (
            <Link to="/cases/new" className={primaryLinkButton}>
              <Plus aria-hidden="true" width={16} height={16} />
              Create BGV case
            </Link>
          )
        }
      />
      <Card>
        <div className="mb-4 flex flex-wrap items-end gap-3">
          <Select
            label="Status"
            className="w-56"
            placeholder="All statuses"
            options={STATUS_OPTIONS}
            value={status}
            onChange={(e) => setStatus(e.target.value)}
          />
          <form
            role="search"
            className="flex gap-2"
            onSubmit={(e) => {
              e.preventDefault();
              setQ(query.trim());
            }}
          >
            <label htmlFor="case-search" className="sr-only">
              Search cases
            </label>
            <input
              id="case-search"
              type="search"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Case ID, candidate name or ID"
              className="focus-ring h-10 w-64 max-w-full rounded-md border border-border-input bg-card px-3 text-body"
            />
            <button
              type="submit"
              className="focus-ring inline-flex h-10 items-center gap-2 rounded-md border border-border-input px-3 text-button hover:bg-canvas"
            >
              <Search aria-hidden="true" width={16} height={16} />
              Search
            </button>
          </form>
        </div>
        {cases.isPending && <LoadingState compact label="Loading cases" />}
        {cases.isError && <ErrorState onRetry={() => void cases.refetch()} />}
        {cases.isSuccess && cases.data.items.length === 0 && (
          <EmptyState title="No cases found" description={status || q ? 'Try different filters.' : 'Create a case from a candidate record.'} />
        )}
        {cases.isSuccess && cases.data.items.length > 0 && (
          <DataTable
            caption="BGV cases"
            rows={cases.data.items}
            rowKey={(c) => c.id}
            columns={[
              {
                key: 'ref', nowrap: true,
                header: 'Case ID',
                render: (c) => (
                  <Link to={`/cases/${c.id}`} className={linkClass}>
                    {c.case_reference}
                  </Link>
                ),
              },
              {
                key: 'candidate',
                header: 'Candidate',
                className: 'min-w-[10rem] px-3 py-3 align-middle',
                render: (c) => (
                  <span>
                    {c.candidate_name}
                    <span className="block text-meta text-ink-secondary">{c.candidate_code}</span>
                  </span>
                ),
              },
              { key: 'status', nowrap: true, header: 'Status', render: (c) => <CaseStatusBadge status={c.status} /> },
              { key: 'outcome', nowrap: true, header: 'Preliminary status', render: (c) => <OutcomeBadge outcome={c.preliminary_outcome} /> },
              {
                key: 'assigned',
                header: 'Assigned to',
                className: 'min-w-[12rem] px-3 py-3 align-middle',
                render: (c) => (
                  <dl className="grid gap-1 text-meta">
                    <div>
                      <dt className="text-ink-secondary">HR</dt>
                      <dd className="text-ink">{c.assigned_hr?.full_name ?? 'Unassigned'}</dd>
                    </div>
                    <div>
                      <dt className="text-ink-secondary">Analyst</dt>
                      <dd className="text-ink">{c.assigned_analyst?.full_name ?? 'Unassigned'}</dd>
                    </div>
                  </dl>
                ),
              },
              { key: 'created', nowrap: true, header: 'Created', render: (c) => formatDate(c.created_at) },
              { key: 'due', nowrap: true, header: 'Due', render: (c) => formatDate(c.due_date) },
            ]}
          />
        )}
      </Card>
    </>
  );
}
