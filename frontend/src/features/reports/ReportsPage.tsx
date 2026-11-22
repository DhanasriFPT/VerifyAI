import {
  AlertTriangle,
  Briefcase,
  CheckCircle2,
  ClipboardCheck,
  Info,
  Search,
  Sparkles,
  type LucideIcon,
} from 'lucide-react';
import { useState } from 'react';
import { Link } from 'react-router-dom';
import {
  Card,
  DataTable,
  EmptyState,
  ErrorState,
  LoadingState,
  MetricCard,
  OutcomeBadge,
  PageHeader,
  PRELIMINARY_STATUS_PRESENTATION,
  Select,
  StatusBadge,
  type PreliminaryOutcome,
} from '../../design-system';
import { formatDate, formatDateTime } from '../../lib/format';
import { linkClass } from '../../lib/linkStyles';
import { CaseStatusBadge } from '../cases/CaseStatusBadge';
import { useReports, type ReportsSummary } from './api';
import { FindingsBarChart, OutcomeDonut } from './ReportCharts';

interface MetricDef {
  key: Exclude<keyof ReportsSummary, 'findings_by_type'>;
  label: string;
  description: string;
  icon: LucideIcon;
  accent?: 'neutral' | 'ok' | 'review' | 'incomplete' | 'ai';
}

// Definitions mirror the API (backend/src/verifyai/modules/reports/schemas.py).
const METRICS: MetricDef[] = [
  { key: 'total_cases', label: 'Total BGV Cases', description: 'All cases except cancelled.', icon: Briefcase },
  {
    key: 'no_mismatch_detected',
    label: 'No Mismatch Detected',
    description: 'Reports where no configured mismatch was detected.',
    icon: CheckCircle2,
    accent: 'ok',
  },
  {
    key: 'review_required',
    label: 'Review Required',
    description: 'Reports with findings that need human review.',
    icon: AlertTriangle,
    accent: 'review',
  },
  {
    key: 'incomplete',
    label: 'Incomplete',
    description: 'Reports where required information or evidence is missing.',
    icon: Info,
    accent: 'incomplete',
  },
  {
    key: 'processing',
    label: 'Processing',
    description: 'Cases whose documents are being read (no report yet).',
    icon: Sparkles,
    accent: 'ai',
  },
  {
    key: 'approved',
    label: 'Completed Reviews',
    description: 'Reports approved by an analyst (human review completed).',
    icon: ClipboardCheck,
    accent: 'ok',
  },
];

const OUTCOMES: PreliminaryOutcome[] = ['NO_MISMATCH_DETECTED', 'REVIEW_REQUIRED', 'INCOMPLETE'];

const OUTCOME_OPTIONS = OUTCOMES.map((o) => ({ value: o, label: PRELIMINARY_STATUS_PRESENTATION[o].label }));
const REVIEW_OPTIONS = [
  { value: 'APPROVED', label: 'Approved by analyst' },
  { value: 'DRAFT', label: 'Awaiting analyst approval' },
];

export function ReportsPage() {
  const [outcome, setOutcome] = useState('');
  const [status, setStatus] = useState('');
  const [query, setQuery] = useState('');
  const [q, setQ] = useState('');
  const reports = useReports({ outcome, status, q });
  const summary = reports.data?.summary;
  const filtered = !!(outcome || status || q);

  return (
    <>
      <PageHeader
        title="Reports"
        description="Preliminary BGV reports: evidence-linked findings for human review and approval."
      />
      <section aria-label="Report metrics" className="mb-6 grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-6">
        {METRICS.map((m) => (
          <MetricCard
            key={m.key}
            label={m.label}
            value={summary?.[m.key]}
            description={m.description}
            icon={m.icon}
            accent={m.accent}
            loading={reports.isPending}
          />
        ))}
      </section>
      {summary && (
        <div className="mb-6 grid grid-cols-1 gap-4 xl:grid-cols-2">
          <OutcomeDonut summary={summary} />
          <FindingsBarChart findings={summary.findings_by_type} />
        </div>
      )}
      <Card>
        <h2 className="mb-3 text-card-title text-ink">Recent reports</h2>
        <div className="mb-4 flex flex-wrap items-end gap-3">
          <Select
            label="Outcome"
            className="w-56"
            placeholder="All outcomes"
            options={OUTCOME_OPTIONS}
            value={outcome}
            onChange={(e) => setOutcome(e.target.value)}
          />
          <Select
            label="Human review"
            className="w-60"
            placeholder="All reports"
            options={REVIEW_OPTIONS}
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
            <label htmlFor="report-search" className="sr-only">
              Search reports
            </label>
            <input
              id="report-search"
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
        {reports.isPending && <LoadingState compact label="Loading reports" />}
        {reports.isError && <ErrorState onRetry={() => void reports.refetch()} />}
        {reports.isSuccess && reports.data.items.length === 0 && (
          <EmptyState
            title="No reports found"
            description={
              filtered ? 'Try different filters.' : 'Reports appear here once an analyst generates a preliminary report.'
            }
          />
        )}
        {reports.isSuccess && reports.data.items.length > 0 && (
          <DataTable
            caption="Preliminary reports"
            rows={reports.data.items}
            rowKey={(r) => r.report_id}
            columns={[
              {
                key: 'candidate',
                header: 'Candidate',
                className: 'min-w-[11rem] px-3 py-3 align-middle',
                render: (r) => (
                  <span>
                    {r.candidate_name}
                    <span className="block text-meta text-ink-secondary">
                      {r.candidate_code}
                      {r.is_synthetic && ' · Demo/test data'}
                    </span>
                  </span>
                ),
              },
              {
                key: 'ref', nowrap: true,
                header: 'Case ID',
                render: (r) => (
                  <Link to={`/cases/${r.case_id}`} className={linkClass}>
                    {r.case_reference}
                  </Link>
                ),
              },
              {
                key: 'updated',
                nowrap: true,
                header: 'Last updated',
                render: (r) => (
                  <span>
                    {formatDateTime(r.last_updated_at)}
                    <span className="block text-meta text-ink-secondary">Created {formatDate(r.case_created_at)}</span>
                  </span>
                ),
              },
              { key: 'outcome', nowrap: true, header: 'Outcome', render: (r) => <OutcomeBadge outcome={r.outcome} /> },
              {
                key: 'findings',
                header: 'Findings',
                render: (r) => (
                  <span>
                    {r.findings}
                    {r.open_findings > 0 && (
                      <span className="block text-meta text-ink-secondary">{r.open_findings} without decision</span>
                    )}
                  </span>
                ),
              },
              {
                key: 'review', nowrap: true,
                header: 'Human review',
                render: (r) =>
                  r.report_status === 'APPROVED' ? (
                    <StatusBadge tone="ok" label={`Approved (v${r.version_no})`} />
                  ) : (
                    <StatusBadge tone="neutral" label={`Draft (v${r.version_no})`} />
                  ),
              },
              { key: 'status', header: 'Case status', render: (r) => <CaseStatusBadge status={r.case_status} /> },
              {
                key: 'view', nowrap: true,
                header: 'Report',
                render: (r) => (
                  <Link
                    to={`/cases/${r.case_id}/report`}
                    className={linkClass}
                    aria-label={`View report for ${r.candidate_name}, ${r.case_reference}`}
                  >
                    View report
                  </Link>
                ),
              },
            ]}
          />
        )}
      </Card>
    </>
  );
}
