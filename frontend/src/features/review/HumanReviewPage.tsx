import { AlertTriangle, FileSearch, FileWarning, MessageSquare } from 'lucide-react';
import { Link } from 'react-router-dom';
import {
  Card,
  DataTable,
  EmptyState,
  ErrorState,
  LoadingState,
  OutcomeBadge,
  PageHeader,
  StatCard,
  Tabs,
} from '../../design-system';
import { daysSince } from '../../lib/format';
import { linkClass } from '../../lib/linkStyles';
import { hasPermission, useMe } from '../auth/useAuth';
import { CaseStatusBadge } from '../cases/CaseStatusBadge';
import { useAnalystQueues, useDashboardSummary, type QueueItem } from '../dashboard/api';

function QueueTable({ rows, caption, empty }: { rows: QueueItem[]; caption: string; empty: string }) {
  if (rows.length === 0) return <EmptyState title={empty} />;
  return (
    <DataTable
      caption={caption}
      rows={rows}
      rowKey={(r) => r.case_id}
      columns={[
        {
          key: 'ref',
          header: 'Case',
          nowrap: true,
          render: (r) => (
            <Link to={`/cases/${r.case_id}`} className={linkClass}>
              {r.case_reference}
            </Link>
          ),
        },
        { key: 'candidate', header: 'Candidate', render: (r) => r.candidate_name },
        { key: 'status', header: 'Case status', render: (r) => <CaseStatusBadge status={r.status} /> },
        { key: 'outcome', header: 'Preliminary status', render: (r) => <OutcomeBadge outcome={r.preliminary_outcome} /> },
        { key: 'analyst', header: 'Assigned to', render: (r) => r.assigned_analyst_name ?? 'Unassigned' },
        { key: 'age', header: 'In status', nowrap: true, render: (r) => daysSince(r.status_changed_at) },
      ]}
    />
  );
}

/** The analyst work queues (oldest first). */
export function AnalystQueues() {
  const queues = useAnalystQueues(true);
  if (queues.isPending) return <LoadingState compact label="Loading queues" />;
  if (queues.isError) return <ErrorState onRetry={() => void queues.refetch()} />;
  return (
    <Tabs
      label="Review queues"
      items={[
        {
          value: 'mine',
          label: 'My queue',
          count: queues.data.my_queue.length,
          content: <QueueTable rows={queues.data.my_queue} caption="My queue" empty="Nothing assigned to you right now" />,
        },
        {
          value: 'unassigned',
          label: 'Unassigned',
          count: queues.data.unassigned.length,
          content: <QueueTable rows={queues.data.unassigned} caption="Unassigned cases awaiting analyst review" empty="No unassigned cases" />,
        },
        {
          value: 'candidate',
          label: 'Awaiting candidate',
          count: queues.data.awaiting_candidate.length,
          content: (
            <QueueTable
              rows={queues.data.awaiting_candidate}
              caption="Cases awaiting candidate clarification"
              empty="No cases awaiting candidate clarification"
            />
          ),
        },
      ]}
    />
  );
}

/** Human Review: where an analyst picks up work. Replaces the earlier placeholder. */
export function HumanReviewPage() {
  const me = useMe().data;
  const summary = useDashboardSummary();
  const s = summary.data;
  const canQueue = hasPermission(me, 'queues:view');
  return (
    <>
      <PageHeader
        title="Human Review"
        description="Cases waiting for a person: extracted values to confirm, findings to decide and candidate clarifications."
      />
      <section aria-label="Review workload" className="mb-6 grid grid-cols-2 gap-4 lg:grid-cols-4">
        <StatCard label="Extraction review" value={s?.extraction_review} loading={summary.isPending} icon={FileSearch} accent="ai" hint="Extracted values to confirm" to="/cases?status=EXTRACTION_REVIEW" />
        <StatCard label="Review required" value={s?.review_required} loading={summary.isPending} icon={AlertTriangle} accent="review" hint="Open cases with findings" to="/cases?view=open&outcome=REVIEW_REQUIRED" />
        <StatCard label="Clarification pending" value={s?.clarification_pending} loading={summary.isPending} icon={MessageSquare} accent="incomplete" hint="Waiting for the candidate" to="/cases?status=CLARIFICATION_REQUIRED" />
        <StatCard label="Documents requiring review" value={s?.documents_requiring_review} loading={summary.isPending} icon={FileWarning} accent="review" hint="Unconfirmed values or reading issues" />
      </section>
      <Card title="Review queues" description="Oldest first.">
        {canQueue ? <AnalystQueues /> : <p className="text-body text-ink-secondary">Review queues are available to BGV analysts and administrators.</p>}
      </Card>
    </>
  );
}
