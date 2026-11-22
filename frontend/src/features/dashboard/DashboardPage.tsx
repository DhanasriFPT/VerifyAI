import {
  AlertTriangle,
  Briefcase,
  CheckCircle2,
  FileSearch,
  FileSignature,
  FileUp,
  MessageSquare,
  ShieldCheck,
  Sparkles,
  type LucideIcon,
} from 'lucide-react';
import { Link } from 'react-router-dom';
import {
  Card,
  DataTable,
  EmptyState,
  ErrorState,
  LoadingState,
  MetricCard,
  OutcomeBadge,
  PageHeader,  Tabs,
} from '../../design-system';
import { CaseStatusBadge } from '../cases/CaseStatusBadge';
import { hasPermission, useMe } from '../auth/useAuth';
import { useAnalystQueues, useDashboardSummary, type DashboardSummary, type QueueItem } from './api';
import { OverviewPanels } from './OverviewPanels';

interface MetricDef {
  key: keyof DashboardSummary;
  label: string;
  description: string;
  icon: LucideIcon;
  accent?: 'neutral' | 'ok' | 'review' | 'incomplete' | 'ai';
}

// Definitions mirror the API (backend/src/verifyai/modules/cases/domain.py).
const METRICS: MetricDef[] = [
  { key: 'total_cases', label: 'Total Cases', description: 'All cases except cancelled.', icon: Briefcase },
  {
    key: 'awaiting_consent',
    label: 'Awaiting Consent',
    description: 'Invited, consent not yet given.',
    icon: FileSignature,
    accent: 'incomplete',
  },
  {
    key: 'awaiting_documents',
    label: 'Awaiting Documents',
    description: 'Candidate information or documents outstanding.',
    icon: FileUp,
    accent: 'incomplete',
  },
  {
    key: 'ai_processing',
    label: 'AI Processing',
    description: 'Documents being read and compared.',
    icon: Sparkles,
    accent: 'ai',
  },
  {
    key: 'extraction_review',
    label: 'Extraction Review',
    description: 'Extracted values awaiting analyst decisions.',
    icon: FileSearch,
    accent: 'ai',
  },
  {
    key: 'review_required',
    label: 'Review Required',
    description: 'Open cases with findings that need human review.',
    icon: AlertTriangle,
    accent: 'review',
  },
  {
    key: 'clarification_pending',
    label: 'Clarification Pending',
    description: 'Waiting for the candidate to answer a question.',
    icon: MessageSquare,
    accent: 'incomplete',
  },
  {
    key: 'ready_for_human_verification',
    label: 'Ready for Human Verification',
    description: 'Preliminary review done; handed to authoritative verification.',
    icon: ShieldCheck,
    accent: 'ok',
  },
  {
    key: 'completed_preliminary_reviews',
    label: 'Completed Preliminary Reviews',
    description: 'Preliminary review closed.',
    icon: CheckCircle2,
    accent: 'ok',
  },
];

function daysSince(iso: string): string {
  const days = Math.max(0, Math.floor((Date.now() - new Date(iso).getTime()) / 86_400_000));
  return days === 0 ? 'Today' : days === 1 ? '1 day' : `${days} days`;
}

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
          render: (r) => (
            <Link to={`/cases/${r.case_id}`} className="focus-ring rounded-sm font-semibold text-blue underline">
              {r.case_reference}
            </Link>
          ),
        },
        { key: 'candidate', header: 'Candidate', render: (r) => r.candidate_name },
        {
          key: 'status',
          header: 'Case status',
          render: (r) => <CaseStatusBadge status={r.status} />,
        },
        {
          key: 'outcome',
          header: 'Preliminary status',
          render: (r) => <OutcomeBadge outcome={r.preliminary_outcome} />,
        },
        { key: 'analyst', header: 'Assigned to', render: (r) => r.assigned_analyst_name ?? 'Unassigned' },
        { key: 'age', header: 'In status', render: (r) => daysSince(r.status_changed_at) },
      ]}
    />
  );
}

function AnalystQueuesCard() {
  const queues = useAnalystQueues(true);
  return (
    <Card title="Analyst queues" description="Oldest first. Cases needing human review or candidate clarification.">
      {queues.isPending && <LoadingState compact label="Loading queues" />}
      {queues.isError && <ErrorState onRetry={() => void queues.refetch()} />}
      {queues.isSuccess && (
        <Tabs
          label="Analyst queues"
          items={[
            {
              value: 'mine',
              label: 'My queue',
              count: queues.data.my_queue.length,
              content: (
                <QueueTable rows={queues.data.my_queue} caption="My queue" empty="Nothing assigned to you right now" />
              ),
            },
            {
              value: 'unassigned',
              label: 'Unassigned',
              count: queues.data.unassigned.length,
              content: (
                <QueueTable
                  rows={queues.data.unassigned}
                  caption="Unassigned cases awaiting analyst review"
                  empty="No unassigned cases"
                />
              ),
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
      )}
    </Card>
  );
}

export function DashboardPage() {
  const me = useMe().data;
  const summary = useDashboardSummary();
  const showQueues = hasPermission(me, 'queues:view');

  return (
    <>
      <PageHeader title="Dashboard" description={`Welcome, ${me?.user.full_name ?? ''}.`} />
      <div className="flex flex-col gap-6">        <section aria-labelledby="case-overview">
          <h2 id="case-overview" className="mb-3 text-section text-ink">
            Case overview
          </h2>
          {summary.isError ? (
            <Card>
              <ErrorState
                title="Case metrics could not be loaded"
                onRetry={() => void summary.refetch()}
              />
            </Card>
          ) : (
            <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
              {METRICS.map((m) => (
                <MetricCard
                  key={m.key}
                  label={m.label}
                  description={m.description}
                  icon={m.icon}
                  accent={m.accent}
                  loading={summary.isPending}
                  value={summary.data?.[m.key]}
                />
              ))}
            </div>
          )}
        </section>
        {showQueues && <AnalystQueuesCard />}
        <OverviewPanels />
      </div>
    </>
  );
}
