import { Send } from 'lucide-react';
import { Alert, Button, DataTable, ErrorState, LoadingState, StatusBadge, useToast, type Column } from '../../../design-system';
import { formatDateTime } from '../../../lib/format';
import { problemMessage } from '../../../lib/problems';
import { useCaseZohoStatus, useSyncCaseZohoStatus, type CaseSyncState, type StatusValueRow } from '../../integrations/api';
import { Block } from './shared';

const STATE: Record<CaseSyncState, { label: string; tone: 'ok' | 'review' | 'error' | 'neutral' }> = {
  READY: { label: 'Not sent yet', tone: 'review' },
  UP_TO_DATE: { label: 'Up to date in Zoho', tone: 'ok' },
  NOT_LINKED: { label: 'Not linked', tone: 'neutral' },
  CANCELLED: { label: 'Not sent', tone: 'neutral' },
  SUPERSEDED: { label: 'Newer case exists', tone: 'neutral' },
  NOT_CONNECTED: { label: 'Zoho not connected', tone: 'neutral' },
  SCOPE_MISSING: { label: 'Read-only connection', tone: 'neutral' },
  MAPPING_REQUIRED: { label: 'Status fields not set', tone: 'neutral' },
};

const COLUMNS: Column<StatusValueRow>[] = [
  { key: 'label', header: 'Value', nowrap: true, render: (v) => v.label },
  { key: 'field', header: 'Zoho field', render: (v) => (v.zoho_field ? <code className="text-meta">{v.zoho_field}</code> : <span className="text-meta text-ink-secondary">Not set</span>) },
  { key: 'value', header: 'Sent as', render: (v) => (v.value ? <code className="text-meta">{v.value}</code> : <span className="text-meta text-ink-secondary">Empty</span>) },
];

/** Case → Candidate Details: the preliminary BGV status VerifyAI sends to the employee's Zoho record. */
export function ZohoStatusPanel({ caseId }: { caseId: string }) {
  const status = useCaseZohoStatus(caseId);
  const sync = useSyncCaseZohoStatus(caseId);
  const toast = useToast();
  const s = status.data;

  return (
    <Block
      title="Zoho People status"
      className="lg:col-span-2"
      description="The BGV status VerifyAI sends to this employee’s record in Zoho People. It is an AI-assisted preliminary BGV result after human review, never an official verification. Documents and findings are never sent."
      actions={
        s?.can_sync ? (
          <Button
            variant={s.state === 'READY' ? 'primary' : 'secondary'}
            loading={sync.isPending}
            onClick={() =>
              sync.mutate(s.state === 'UP_TO_DATE', {
                onSuccess: () => toast.success('Status sent to Zoho People', `${s.case_reference} is up to date in Zoho.`),
              })
            }
          >
            <Send aria-hidden="true" width={16} height={16} />
            {s.state === 'READY' ? 'Send status to Zoho' : 'Send again'}
          </Button>
        ) : undefined
      }
    >
      {status.isPending && <LoadingState compact label="Loading Zoho status" />}
      {status.isError && <ErrorState description={problemMessage(status.error)} onRetry={() => void status.refetch()} />}
      {s && (
        <div className="flex flex-col gap-3">
          <p className="flex flex-wrap items-center gap-2 text-body text-ink">
            <StatusBadge tone={STATE[s.state].tone} label={STATE[s.state].label} />
            <span className="text-ink-secondary">{s.message}</span>
          </p>
          {sync.isError && <Alert tone="error">{problemMessage(sync.error)}</Alert>}
          {s.values.length > 0 && <DataTable caption="Values sent to Zoho People" rows={s.values} rowKey={(v) => v.key} columns={COLUMNS} />}
          {s.last_push && (
            <p className="text-meta text-ink-secondary">
              Last attempt: {s.last_push.result === 'SENT' ? 'sent' : 'not sent'} on {formatDateTime(s.last_push.at)}
              {s.last_push.by_name ? ` by ${s.last_push.by_name}` : ''}
              {s.last_push.error ? `. ${s.last_push.error}` : '.'}
            </p>
          )}
        </div>
      )}
    </Block>
  );
}
