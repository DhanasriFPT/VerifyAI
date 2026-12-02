import { CheckCircle2, Link2, Plug, RefreshCw, Unplug, Users } from 'lucide-react';
import { useState } from 'react';
import { Link } from 'react-router-dom';
import { Alert, Button, Card, ConfirmDialog, DataTable, DetailList, EmptyState, ErrorState, PageHeader, Skeleton, StatusBadge, useToast, type Column } from '../../design-system';
import { formatDateTime } from '../../lib/format';
import { secondaryLinkButton } from '../../lib/linkStyles';
import { problemMessage } from '../../lib/problems';
import { hasPermission, useMe } from '../auth/useAuth';
import {
  useZohoConnect,
  useZohoConnection,
  useZohoDisconnect,
  useZohoHistory,
  useZohoTest,
  type SyncKind,
  type SyncLog,
  type SyncStatus,
  type TestResult,
  type ZohoConnection,
  type ZohoStatus,
} from './api';
import { FieldMappingCard } from './FieldMappingCard';
import { StatusSyncCard } from './StatusSyncCard';
import { WebhookCard } from './WebhookCard';

const STATUS: Record<ZohoStatus, { label: string; tone: 'ok' | 'review' | 'error' | 'neutral' }> = {
  CONNECTED: { label: 'Connected', tone: 'ok' },
  NOT_CONNECTED: { label: 'Not connected', tone: 'neutral' },
  NOT_CONFIGURED: { label: 'Not configured', tone: 'neutral' },
  ERROR: { label: 'Reconnect required', tone: 'error' },
};

const KIND_LABEL: Record<SyncKind, string> = {
  CONNECTION_TEST: 'Connection test',
  EMPLOYEE_IMPORT: 'Employee import',
  STATUS_PUSH: 'Status sent to Zoho',
  WEBHOOK: 'Zoho event',
};

const RESULT: Record<SyncStatus, { label: string; tone: 'ok' | 'review' | 'error' | 'neutral' }> = {
  SUCCEEDED: { label: 'Succeeded', tone: 'ok' },
  PARTIAL: { label: 'Partly completed', tone: 'review' },
  FAILED: { label: 'Failed', tone: 'error' },
  RUNNING: { label: 'Running', tone: 'neutral' },
};

export function ZohoStatusBadge({ status }: { status: ZohoStatus }) {
  return <StatusBadge tone={STATUS[status].tone} label={STATUS[status].label} />;
}

function summaryText(s: SyncLog): string {
  if (s.error) return s.error;
  if (s.kind === 'CONNECTION_TEST') return `Zoho People answered (${s.summary.records_read ?? 0} record read).`;
  return Object.entries(s.summary)
    .map(([k, v]) => `${k.replace(/_/g, ' ')}: ${v}`)
    .join(', ');
}

const HISTORY_COLUMNS: Column<SyncLog>[] = [
  { key: 'started', header: 'Started', nowrap: true, render: (s) => formatDateTime(s.started_at) },
  { key: 'kind', header: 'Activity', nowrap: true, render: (s) => KIND_LABEL[s.kind] },
  { key: 'result', header: 'Result', nowrap: true, render: (s) => <StatusBadge tone={RESULT[s.status].tone} label={RESULT[s.status].label} /> },
  { key: 'details', header: 'Details', render: (s) => <span className="text-meta">{summaryText(s)}</span> },
  { key: 'by', header: 'Started by', render: (s) => s.triggered_by_name ?? 'System' },
];

function ConnectionDetails({ c }: { c: ZohoConnection }) {
  const connected = c.status === 'CONNECTED' || c.status === 'ERROR';
  const lastTest = c.last_tested_at ? (
    <span className="flex flex-wrap items-center gap-2">
      {formatDateTime(c.last_tested_at)}
      <StatusBadge tone={c.last_test_ok ? 'ok' : 'error'} label={c.last_test_ok ? 'Succeeded' : 'Failed'} />
    </span>
  ) : (
    'Not tested yet'
  );
  return (
    <DetailList
      items={[
        ['Status', <ZohoStatusBadge key="s" status={c.status} />],
        ...(connected
          ? ([
              ['Connected with', c.credential_source === 'ENVIRONMENT' ? 'Server-configured token' : 'Zoho sign-in (OAuth consent)'],
              ['Connected by', c.connected_by_name ?? '-'],
              ['Connected on', c.connected_at ? formatDateTime(c.connected_at) : '-'],
              ['Access granted', <code key="sc" className="break-all text-meta">{c.scopes}</code>],
            ] as Array<[string, React.ReactNode]>)
          : []),
        ['Zoho sign-in server', c.accounts_server],
        ['Zoho People API', c.api_base_url],
        ['Last connection test', lastTest],
        ['Last employee sync', c.last_sync_at ? formatDateTime(c.last_sync_at) : 'Never'],
      ]}
    />
  );
}

/** Admin → Integrations → Zoho People: connection status, connect/test/disconnect, sync history. */
export function ZohoPeoplePage() {
  const me = useMe();
  const canManage = hasPermission(me.data, 'integrations:manage');
  const canImport = hasPermission(me.data, 'candidates:import');
  const conn = useZohoConnection();
  const history = useZohoHistory();
  const connect = useZohoConnect();
  const test = useZohoTest();
  const disconnect = useZohoDisconnect();
  const toast = useToast();
  const [confirm, setConfirm] = useState(false);
  const [lastTest, setLastTest] = useState<TestResult | null>(null);

  const c = conn.data;
  const connected = c?.status === 'CONNECTED' || c?.status === 'ERROR';
  const busy = connect.isPending || test.isPending || disconnect.isPending;
  const actionError = connect.error ?? disconnect.error ?? test.error;

  return (
    <>
      <PageHeader
        title="Zoho People"
        description="Use your organisation’s Zoho People account as the source of employee and candidate records for preliminary BGV."
      />
      <Alert tone="info" className="mb-4">
        VerifyAI reads only the employee fields it needs. Results sent back to Zoho are AI-assisted preliminary BGV results after human review, never an
        official verification. Candidate documents, OCR text and AI working notes are never sent to Zoho.
      </Alert>

      {conn.isPending && <Skeleton className="h-64" />}
      {conn.isError && <ErrorState description={problemMessage(conn.error)} onRetry={() => void conn.refetch()} />}

      {c && (
        <div className="flex flex-col gap-4">
          {c.status === 'NOT_CONFIGURED' && (
            <Alert tone="warning">
              <p>Zoho People is not configured on the server yet. An administrator of the server must set these environment variables:</p>
              <ul className="mt-1 list-disc pl-5">
                {c.missing_settings.map((m) => (
                  <li key={m}>
                    <code>{m}</code>
                  </li>
                ))}
              </ul>
              <p className="mt-1">
                Register VerifyAI as a server-based application in your Zoho API Console with this redirect URI:{' '}
                <code className="break-all">{c.redirect_uri ?? `${window.location.origin}/integrations/zoho/callback`}</code>
              </p>
            </Alert>
          )}
          {c.status === 'ERROR' && (
            <Alert tone="error">{c.last_error ?? 'Zoho no longer accepts the saved authorisation.'} Select Connect to sign in to Zoho again.</Alert>
          )}
          {actionError && <Alert tone="error">{problemMessage(actionError)}</Alert>}
          {lastTest && <Alert tone={lastTest.ok ? 'info' : 'error'}>{lastTest.message}</Alert>}

          <Card
            title="Connection"
            actions={
              canManage ? (
                <div className="flex flex-wrap gap-2">
                  {c.status !== 'CONNECTED' && (
                    <Button disabled={!c.configured || busy} loading={connect.isPending && connect.variables === 'oauth'} onClick={() => connect.mutate('oauth')}>
                      <Link2 aria-hidden="true" width={16} height={16} />
                      {c.status === 'ERROR' ? 'Connect again' : 'Connect'}
                    </Button>
                  )}
                  {c.status !== 'CONNECTED' && c.environment_token_available && (
                    <Button
                      variant="secondary"
                      disabled={!c.configured || busy}
                      loading={connect.isPending && connect.variables === 'environment_token'}
                      onClick={() =>
                        connect.mutate('environment_token', { onSuccess: () => toast.success('Zoho People connected', 'Using the token configured on the server.') })
                      }
                    >
                      <Plug aria-hidden="true" width={16} height={16} />
                      Connect with server token
                    </Button>
                  )}
                  {connected && (
                    <Button
                      variant="secondary"
                      disabled={busy}
                      loading={test.isPending}
                      onClick={() => test.mutate(undefined, { onSuccess: (r) => setLastTest(r), onError: () => setLastTest(null) })}
                    >
                      <CheckCircle2 aria-hidden="true" width={16} height={16} />
                      Test connection
                    </Button>
                  )}
                  {connected && (
                    <Button variant="secondary" disabled={busy} onClick={() => setConfirm(true)}>
                      <Unplug aria-hidden="true" width={16} height={16} />
                      Disconnect
                    </Button>
                  )}
                </div>
              ) : undefined
            }
          >
            <ConnectionDetails c={c} />
          </Card>

          <FieldMappingCard canManage={canManage} connected={c.status === 'CONNECTED'} />

          <StatusSyncCard c={c} canManage={canManage} />

          <WebhookCard canManage={canManage} />

          <Card
            title="Employee sync"
            description="Import employees from Zoho People as VerifyAI candidates, without creating duplicates."
            actions={
              canImport && c.status === 'CONNECTED' ? (
                <Link to="/candidates/import-zoho" className={secondaryLinkButton}>
                  <Users aria-hidden="true" width={16} height={16} />
                  Preview employees
                </Link>
              ) : undefined
            }
          >
            <p className="text-body text-ink-secondary">
              HR can preview Zoho employees under Candidates → Import from Zoho. The preview shows how each employee maps to a candidate and which ones cannot
              be imported; it does not create candidates yet.
            </p>
          </Card>

          <Card
            title="Sync history"
            description="Connection tests, imports and status updates. Records and tokens are never stored here."
            actions={
              <Button variant="ghost" onClick={() => void history.refetch()} disabled={history.isFetching} aria-label="Refresh sync history">
                <RefreshCw aria-hidden="true" width={16} height={16} />
              </Button>
            }
          >
            {history.isPending && <Skeleton className="h-24" />}
            {history.isError && <ErrorState description={problemMessage(history.error)} onRetry={() => void history.refetch()} />}
            {history.isSuccess && history.data.length === 0 && <EmptyState title="No activity yet" description="Tests and imports appear here." />}
            {history.isSuccess && history.data.length > 0 && <DataTable caption="Zoho People sync history" rows={history.data} rowKey={(s) => s.id} columns={HISTORY_COLUMNS} />}
          </Card>
        </div>
      )}

      <ConfirmDialog
        open={confirm}
        onOpenChange={setConfirm}
        title="Disconnect Zoho People?"
        confirmLabel="Disconnect"
        busy={disconnect.isPending}
        onConfirm={() =>
          disconnect.mutate(undefined, {
            onSuccess: () => {
              setConfirm(false);
              setLastTest(null);
              toast.success('Zoho People disconnected', 'VerifyAI deleted its saved authorisation. Imported candidates are kept.');
            },
            onError: () => setConfirm(false),
          })
        }
      >
        VerifyAI deletes its saved Zoho authorisation and asks Zoho to revoke it. Candidates and BGV cases already in VerifyAI are not changed.
      </ConfirmDialog>
    </>
  );
}
