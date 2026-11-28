import { AlertTriangle, CheckCircle2, Clock, Scale } from 'lucide-react';
import { useState } from 'react';
import { Link } from 'react-router-dom';
import { Alert, Card, DataTable, EmptyState, ErrorState, FilterBar, LoadingState, MetricCard, PageHeader, Select, StatusBadge } from '../../design-system';
import { formatDate, formatDateTime } from '../../lib/format';
import { linkClass } from '../../lib/linkStyles';
import { problemMessage } from '../../lib/problems';
import { ACTION_LABEL, findingTitle } from '../discrepancies/presentation';
import { SeverityBadge } from '../discrepancies/RuleAssessment';
import { useDiscrepanciesList, type ReviewState } from './api';
import { SearchBox } from './SearchBox';

const STATE: Record<ReviewState, { label: string; tone: 'review' | 'incomplete' | 'ok' }> = {
  OPEN: { label: 'Needs a decision', tone: 'review' },
  FOLLOW_UP: { label: 'Follow-up outside VerifyAI', tone: 'incomplete' },
  RESOLVED: { label: 'Decided', tone: 'ok' },
};

const SEVERITY_OPTIONS = [
  { value: 'MEDIUM', label: 'Medium' },
  { value: 'LOW', label: 'Low' },
  { value: 'HIGH', label: 'High' },
];

type StateFilter = ReviewState | 'ALL';

/** Findings of the comparison rules across all cases, with what a person should do next. */
export function DiscrepanciesListPage() {
  const [state, setState] = useState<StateFilter>('OPEN');
  const [severity, setSeverity] = useState('');
  const [q, setQ] = useState('');
  const list = useDiscrepanciesList({ state: state === 'ALL' ? '' : state, severity, q });
  const s = list.data?.summary;
  const common = Object.entries(s?.by_title ?? {});

  return (
    <>
      <PageHeader title="Discrepancies" description="Evidence-linked findings from the comparison rules that need human review or candidate clarification." />
      <section aria-label="Discrepancy metrics" className="mb-6 grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <MetricCard label="Findings" value={s?.total} description="From each case's latest comparison run." icon={Scale} loading={list.isPending} />
        <MetricCard label="Need a decision" value={s?.open} description="No reviewer decision recorded yet." icon={AlertTriangle} accent="review" loading={list.isPending} />
        <MetricCard label="Follow-up" value={s?.follow_up} description="Decided; needs confirmation outside VerifyAI." icon={Clock} accent="incomplete" loading={list.isPending} />
        <MetricCard label="Decided" value={s?.resolved} description="A reviewer recorded a decision." icon={CheckCircle2} accent="ok" loading={list.isPending} />
      </section>
      {common.length > 0 && (
        <Card className="mb-4">
          <h2 className="mb-2 text-card-title text-ink">Most common open findings</h2>
          <ul className="flex flex-wrap gap-2" aria-label="Most common open findings">
            {common.map(([title, n]) => (
              <li key={title} className="rounded-md border border-border bg-canvas px-2 py-1 text-meta text-ink">
                {title} <span className="font-semibold">({n})</span>
              </li>
            ))}
          </ul>
        </Card>
      )}
      <Alert tone="info" className="mb-4">
        A discrepancy means sources differ or something is missing. It is a prompt for human review, not a conclusion about the candidate.
      </Alert>
      <Card>
        <div className="mb-4 flex flex-col gap-3">
          <FilterBar<StateFilter>
            label="Review state"
            value={state}
            onChange={setState}
            options={[
              { value: 'OPEN', label: 'Needs a decision', count: s?.open },
              { value: 'FOLLOW_UP', label: 'Follow-up', count: s?.follow_up },
              { value: 'RESOLVED', label: 'Decided', count: s?.resolved },
              { value: 'ALL', label: 'All', count: s?.total },
            ]}
          />
          <div className="flex flex-wrap items-end gap-3">
            <Select label="Severity" className="w-60" placeholder="All severities" options={SEVERITY_OPTIONS} value={severity} onChange={(e) => setSeverity(e.target.value)} />
            <SearchBox id="discrepancy-search" label="Search discrepancies" placeholder="Case ID, candidate or finding" onSearch={setQ} />
          </div>
        </div>
        {list.isPending && <LoadingState compact label="Loading discrepancies" />}
        {list.isError && <ErrorState description={problemMessage(list.error)} onRetry={() => void list.refetch()} />}
        {list.isSuccess && list.data.items.length === 0 && (
          <EmptyState
            title={state === 'OPEN' && !severity && !q ? 'No findings need a decision' : 'No discrepancies found'}
            description={state === 'OPEN' && !severity && !q ? 'Every finding from the latest comparison runs has a reviewer decision.' : 'Try different filters.'}
          />
        )}
        {list.isSuccess && list.data.items.length > 0 && (
          <DataTable
            caption="Discrepancies"
            rows={list.data.items}
            rowKey={(d) => d.id}
            columns={[
              {
                key: 'finding',
                header: 'Finding',
                className: 'min-w-[14rem] px-3 py-3 align-middle',
                render: (d) => (
                  <span>
                    <span className="font-semibold">{findingTitle(d)}</span>
                    {d.difference && <span className="block text-meta text-ink-secondary">{d.difference}</span>}
                    <span className="block text-meta text-ink-secondary">Rule {d.rule_id}</span>
                  </span>
                ),
              },
              {
                key: 'case',
                header: 'Candidate / case',
                render: (d) => (
                  <span>
                    {d.candidate_name}
                    <span className="block">
                      <Link to={`/cases/${d.case_id}?tab=discrepancies`} className={linkClass} aria-label={`Open findings of ${d.case_reference}`}>
                        {d.case_reference}
                      </Link>
                    </span>
                  </span>
                ),
              },
              {
                key: 'severity',
                nowrap: true,
                header: 'Severity',
                render: (d) => (d.severity ? <SeverityBadge severity={d.severity} /> : <span className="text-meta text-ink-secondary">Not assessed</span>),
              },
              {
                key: 'next',
                header: 'Recommended next step',
                render: (d) => (d.recommended_action ? ACTION_LABEL[d.recommended_action] ?? d.recommended_action : <span className="text-ink-secondary">Review the evidence</span>),
              },
              {
                key: 'state',
                nowrap: true,
                header: 'Review',
                render: (d) => (
                  <span className="flex flex-col items-start gap-1">
                    <StatusBadge tone={STATE[d.state].tone} label={STATE[d.state].label} />
                    {d.decided_at && <span className="text-meta text-ink-secondary">{formatDateTime(d.decided_at)}</span>}
                  </span>
                ),
              },
              { key: 'detected', nowrap: true, header: 'Detected', render: (d) => formatDate(d.detected_at) },
            ]}
          />
        )}
      </Card>
    </>
  );
}
