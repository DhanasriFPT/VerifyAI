import { AlertCircle, Plus, X } from 'lucide-react';
import { Link, useSearchParams } from 'react-router-dom';
import {
  Card,
  Checkbox,
  DataTable,
  EmptyState,
  ErrorState,
  FilterBar,
  MiniProgress,
  OutcomeBadge,
  PageHeader,
  PRELIMINARY_STATUS_PRESENTATION,
  SearchInput,
  Select,
  Skeleton,
} from '../../design-system';
import { formatDate } from '../../lib/format';
import { linkClass, primaryLinkButton } from '../../lib/linkStyles';
import { hasPermission, useMe } from '../auth/useAuth';
import { useCases, type CaseSummary } from './api';
import { CASE_STATUS_LABELS, type CaseStatus } from './caseStatus';
import { CaseStatusBadge } from './CaseStatusBadge';
import { CASE_STEPS, caseStepsDone } from './caseProgress';

/** Quick views: plain-language groups of case statuses. */
const VIEWS = {
  all: { label: 'All', statuses: [] as CaseStatus[] },
  open: {
    label: 'Open',
    statuses: [
      'DRAFT', 'INVITED', 'CONSENT_PENDING', 'INFORMATION_PENDING', 'DOCUMENTS_PENDING', 'AI_PROCESSING',
      'EXTRACTION_REVIEW', 'PRELIMINARY_REVIEW', 'CLARIFICATION_REQUIRED', 'ANALYST_REVIEW',
    ] as CaseStatus[],
  },
  candidate: {
    label: 'With candidate',
    statuses: ['INVITED', 'CONSENT_PENDING', 'INFORMATION_PENDING', 'DOCUMENTS_PENDING', 'CLARIFICATION_REQUIRED'] as CaseStatus[],
  },
  processing: { label: 'Processing', statuses: ['AI_PROCESSING'] as CaseStatus[] },
  review: { label: 'In review', statuses: ['EXTRACTION_REVIEW', 'PRELIMINARY_REVIEW', 'ANALYST_REVIEW'] as CaseStatus[] },
  completed: {
    label: 'Completed',
    statuses: ['READY_FOR_AUTHORITATIVE_VERIFICATION', 'PRELIMINARY_REVIEW_COMPLETED'] as CaseStatus[],
  },
  cancelled: { label: 'Cancelled', statuses: ['CANCELLED'] as CaseStatus[] },
} as const;
type View = keyof typeof VIEWS;

const OUTCOME_OPTIONS = [
  ...(['REVIEW_REQUIRED', 'INCOMPLETE', 'NO_MISMATCH_DETECTED'] as const).map((o) => ({
    value: o,
    label: PRELIMINARY_STATUS_PRESENTATION[o].label,
  })),
  { value: 'NOT_STARTED', label: 'Not started' },
];

const isView = (v: string | null): v is View => v !== null && v in VIEWS;
const isStatus = (v: string): v is CaseStatus => v in CASE_STATUS_LABELS;

function overdue(c: CaseSummary): boolean {
  if (!c.due_date) return false;
  const closed = ['READY_FOR_AUTHORITATIVE_VERIFICATION', 'PRELIMINARY_REVIEW_COMPLETED', 'CANCELLED'].includes(c.status);
  return !closed && c.due_date < new Date().toISOString().slice(0, 10);
}

export function CaseListPage() {
  const me = useMe().data;
  const [params, setParams] = useSearchParams();
  const view: View = isView(params.get('view')) ? (params.get('view') as View) : 'all';
  // Specific statuses (e.g. from a dashboard link) narrow the view further.
  const statuses = params.getAll('status').filter(isStatus);
  const outcome = params.get('outcome') ?? '';
  const q = params.get('q') ?? '';
  const mine = params.get('mine') === '1';

  const effectiveStatuses = statuses.length ? statuses : [...VIEWS[view].statuses];
  const cases = useCases({ status: effectiveStatuses, outcome: outcome ? [outcome] : undefined, q, assignedToMe: mine });

  const update = (changes: Record<string, string | null>, clearStatus = false) =>
    setParams((p) => {
      const next = new URLSearchParams(p);
      if (clearStatus) next.delete('status');
      for (const [k, v] of Object.entries(changes)) {
        if (v) next.set(k, v);
        else next.delete(k);
      }
      return next;
    });
  const filtered = view !== 'all' || statuses.length > 0 || !!outcome || !!q || mine;
  const items = cases.data?.items ?? [];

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
        <div className="mb-4 flex flex-col gap-3">
          <FilterBar
            label="Case views"
            value={statuses.length ? ('' as View) : view}
            onChange={(v) => update({ view: v === 'all' ? null : v }, true)}
            options={(Object.keys(VIEWS) as View[]).map((v) => ({ value: v, label: VIEWS[v].label }))}
          />
          <div className="flex flex-wrap items-end gap-3">
            <SearchInput
              label="Search cases"
              placeholder="Case ID, name or candidate ID"
              value={q}
              onSearch={(v) => update({ q: v || null })}
              className="w-full max-w-md"
            />
            <Select
              label="Preliminary status"
              className="w-52"
              placeholder="Any outcome"
              options={OUTCOME_OPTIONS}
              value={outcome}
              onChange={(e) => update({ outcome: e.target.value || null })}
            />
            <div className="pb-2">
              <Checkbox label="Assigned to me" checked={mine} onChange={(e) => update({ mine: e.target.checked ? '1' : null })} />
            </div>
          </div>
          {statuses.length > 0 && (
            <div className="flex flex-wrap items-center gap-2 text-meta">
              <span className="text-ink-secondary">Showing status:</span>
              <button
                type="button"
                onClick={() => update({}, true)}
                className="focus-ring inline-flex items-center gap-1 rounded-md border border-blue bg-status-incomplete-bg px-2 py-1 font-semibold text-blue"
                aria-label={`Remove status filter ${statuses.map((st) => CASE_STATUS_LABELS[st]).join(', ')}`}
              >
                {statuses.map((st) => CASE_STATUS_LABELS[st]).join(', ')}
                <X aria-hidden="true" width={12} height={12} />
              </button>
            </div>
          )}
        </div>

        {cases.isPending && <Skeleton lines={6} label="Loading cases" />}
        {cases.isError && <ErrorState onRetry={() => void cases.refetch()} />}
        {cases.isSuccess && items.length === 0 && (
          <EmptyState title="No cases found" description={filtered ? 'Try a different view or clear the filters.' : 'Create a case from a candidate record.'} />
        )}
        {cases.isSuccess && items.length > 0 && (
          <>
            <p className="mb-2 text-meta text-ink-secondary" aria-live="polite">
              {items.length}
              {cases.data.next_cursor ? '+' : ''} case{items.length === 1 ? '' : 's'}
              {filtered ? ' match these filters' : ''}
            </p>
            <DataTable
              caption="BGV cases"
              rows={items}
              rowKey={(c) => c.id}
              columns={[
                {
                  key: 'candidate',
                  header: 'Candidate',
                  render: (c) => (
                    <span className="block min-w-[10rem]">
                      <Link to={`/cases/${c.id}`} className={linkClass}>
                        {c.candidate_name}
                      </Link>
                      <span className="block text-meta text-ink-secondary">{c.candidate_code}</span>
                    </span>
                  ),
                },
                {
                  key: 'ref',
                  header: 'Case ID',
                  nowrap: true,
                  render: (c) => (
                    <Link to={`/cases/${c.id}`} className="focus-ring rounded-sm font-mono text-meta font-semibold text-navy hover:underline">
                      {c.case_reference}
                    </Link>
                  ),
                },
                {
                  key: 'status',
                  header: 'Stage',
                  render: (c) => (
                    <span className="flex flex-col items-start gap-1.5">
                      <CaseStatusBadge status={c.status} />
                      {c.status !== 'CANCELLED' && (
                        <MiniProgress
                          done={caseStepsDone(c.status)}
                          total={CASE_STEPS.length}
                          label={`${caseStepsDone(c.status)} of ${CASE_STEPS.length} steps complete`}
                        />
                      )}
                    </span>
                  ),
                },
                { key: 'outcome', header: 'Preliminary status', render: (c) => <OutcomeBadge outcome={c.preliminary_outcome} /> },
                {
                  key: 'people',
                  header: 'Assigned',
                  render: (c) => (
                    <span className="block max-w-[14rem]">
                      <span className="block truncate text-body text-ink" title={c.assigned_analyst?.full_name ?? undefined}>
                        {c.assigned_analyst?.full_name ?? 'No analyst yet'}
                      </span>
                      <span className="block truncate text-meta text-ink-secondary" title={c.assigned_hr?.full_name ?? undefined}>
                        HR: {c.assigned_hr?.full_name ?? 'Unassigned'}
                      </span>
                    </span>
                  ),
                },
                { key: 'created', header: 'Created', nowrap: true, render: (c) => formatDate(c.created_at) },
                {
                  key: 'due',
                  header: 'Due',
                  nowrap: true,
                  render: (c) =>
                    overdue(c) ? (
                      <span className="inline-flex items-center gap-1 font-semibold text-status-error">
                        <AlertCircle aria-hidden="true" width={14} height={14} />
                        {formatDate(c.due_date)}
                        <span className="sr-only"> (overdue)</span>
                      </span>
                    ) : (
                      formatDate(c.due_date)
                    ),
                },
              ]}
            />
          </>
        )}
      </Card>
    </>
  );
}
