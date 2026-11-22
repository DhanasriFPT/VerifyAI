import { useMutation, useQuery } from '@tanstack/react-query';
import { ShieldCheck } from 'lucide-react';
import {
  Alert,
  Button,
  DataTable,
  EmptyState,
  ErrorState,
  LoadingState,
  StatusBadge,
  type StatusTone,
} from '../../design-system';
import { apiFetch } from '../../lib/api';
import { formatDateTime } from '../../lib/format';

interface AuditRow {
  id: string;
  seq: number;
  occurred_at: string;
  actor_type: string;
  actor_id: string | null;
  action: string;
  entity_type: string | null;
  entity_id: string | null;
  outcome: 'SUCCESS' | 'FAILURE' | 'DENIED';
}

interface ChainResult {
  valid: boolean;
  checked: number;
  first_broken_seq: number | null;
}

const OUTCOME_TONE: Record<AuditRow['outcome'], StatusTone> = {
  SUCCESS: 'neutral',
  FAILURE: 'review',
  DENIED: 'error',
};

const OUTCOME_LABEL: Record<AuditRow['outcome'], string> = {
  SUCCESS: 'Success',
  FAILURE: 'Failure',
  DENIED: 'Denied',
};

/** Append-only, hash-chained audit history (Administration > Audit log). */
export function AuditLogPanel() {
  const logs = useQuery({
    queryKey: ['audit-logs'],
    queryFn: ({ signal }) => apiFetch<{ items: AuditRow[] }>('/audit-logs?limit=100', { signal }),
  });
  const verify = useMutation({ mutationFn: () => apiFetch<ChainResult>('/audit-logs/verify') });

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="text-body text-ink-secondary">
          Tamper-evident record of security and workflow events in your organization.
        </p>
        <Button variant="secondary" loading={verify.isPending} onClick={() => verify.mutate()}>
          <ShieldCheck aria-hidden="true" width={16} height={16} />
          Verify integrity
        </Button>
      </div>
      <div aria-live="polite">
        {verify.isSuccess &&
          (verify.data.valid ? (
            <Alert tone="info" title="Integrity check completed">
              {verify.data.checked} entries checked. The hash chain is intact.
            </Alert>
          ) : (
            <Alert tone="error" title="Integrity check found a problem">
              The hash chain breaks at entry #{verify.data.first_broken_seq}. Escalate to your security
              team.
            </Alert>
          ))}
        {verify.isError && <Alert tone="error">The integrity check could not be completed.</Alert>}
      </div>
      {logs.isPending && <LoadingState compact label="Loading audit log" />}
      {logs.isError && <ErrorState onRetry={() => void logs.refetch()} />}
      {logs.isSuccess && logs.data.items.length === 0 && <EmptyState title="No audit events yet" />}
      {logs.isSuccess && logs.data.items.length > 0 && (
        <DataTable
          caption="Audit events, newest first"
          rows={logs.data.items}
          rowKey={(r) => r.id}
          columns={[
            { key: 'seq', nowrap: true, header: '#', render: (r) => r.seq },
            { key: 'time', nowrap: true, header: 'Time', render: (r) => formatDateTime(r.occurred_at) },
            { key: 'action', nowrap: true, header: 'Action', render: (r) => <code className="text-meta">{r.action}</code> },
            { key: 'actor', header: 'Actor', render: (r) => r.actor_type },
            {
              key: 'outcome', nowrap: true,
              header: 'Outcome',
              render: (r) => <StatusBadge tone={OUTCOME_TONE[r.outcome]} label={OUTCOME_LABEL[r.outcome]} />,
            },
            { key: 'entity', header: 'Entity', render: (r) => r.entity_type ?? '-' },
          ]}
        />
      )}
    </div>
  );
}
