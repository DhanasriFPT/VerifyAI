import { Copy, KeyRound, RefreshCw, ShieldOff } from 'lucide-react';
import { useState } from 'react';
import { Alert, Button, Card, ConfirmDialog, DataTable, DetailList, EmptyState, ErrorState, Skeleton, StatusBadge, useToast, type Column } from '../../design-system';
import { formatDateTime } from '../../lib/format';
import { problemMessage } from '../../lib/problems';
import { useIssueWebhookKey, useRevokeWebhookKey, useWebhookEvents, useWebhookSettings, type WebhookEvent, type WebhookResult } from './api';

const RESULT: Record<WebhookResult, { label: string; tone: 'ok' | 'review' | 'error' | 'neutral' }> = {
  CREATED: { label: 'Candidate created', tone: 'ok' },
  UPDATED: { label: 'Candidate updated', tone: 'ok' },
  UNCHANGED: { label: 'No change', tone: 'neutral' },
  SKIPPED: { label: 'Needs HR', tone: 'review' },
  NOT_FOUND: { label: 'Not in Zoho', tone: 'neutral' },
  DUPLICATE: { label: 'Duplicate ignored', tone: 'neutral' },
  FAILED: { label: 'Failed', tone: 'error' },
};

const EVENT_COLUMNS: Column<WebhookEvent>[] = [
  { key: 'at', header: 'Received', nowrap: true, render: (e) => formatDateTime(e.received_at) },
  { key: 'event', header: 'Event', render: (e) => e.event_type ?? '-' },
  { key: 'employee', header: 'Zoho employee', nowrap: true, render: (e) => e.external_employee_id ?? '-' },
  { key: 'result', header: 'Result', nowrap: true, render: (e) => <StatusBadge tone={RESULT[e.result].tone} label={RESULT[e.result].label} /> },
  { key: 'details', header: 'Details', render: (e) => <span className="text-meta">{e.error ?? e.candidate_code ?? ''}</span> },
];

async function copyText(text: string): Promise<boolean> {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    return false;
  }
}

/** Admin → Integrations → Zoho People: the webhook Zoho calls when an employee changes. */
export function WebhookCard({ canManage }: { canManage: boolean }) {
  const settings = useWebhookSettings();
  const events = useWebhookEvents();
  const issue = useIssueWebhookKey();
  const revoke = useRevokeWebhookKey();
  const toast = useToast();
  const [secret, setSecret] = useState<string | null>(null);
  const [confirm, setConfirm] = useState<'rotate' | 'revoke' | null>(null);
  const s = settings.data;
  const url = s ? `${window.location.origin}${s.path}` : '';

  const doIssue = () =>
    issue.mutate(undefined, {
      onSuccess: (r) => {
        setSecret(r.token);
        setConfirm(null);
      },
      onError: () => setConfirm(null),
    });

  return (
    <Card
      title="Employee webhook"
      description="Zoho People calls this webhook when an employee is added or changed. VerifyAI reads the employee again from Zoho and creates or updates the candidate, without duplicates."
      actions={
        canManage && s ? (
          <div className="flex flex-wrap gap-2">
            <Button variant={s.key.active ? 'secondary' : 'primary'} loading={issue.isPending} onClick={() => (s.key.active ? setConfirm('rotate') : doIssue())}>
              {s.key.active ? <RefreshCw aria-hidden="true" width={16} height={16} /> : <KeyRound aria-hidden="true" width={16} height={16} />}
              {s.key.active ? 'Replace secret' : 'Create secret'}
            </Button>
            {s.key.active && (
              <Button variant="secondary" disabled={revoke.isPending} onClick={() => setConfirm('revoke')}>
                <ShieldOff aria-hidden="true" width={16} height={16} />
                Turn off webhook
              </Button>
            )}
          </div>
        ) : undefined
      }
    >
      {settings.isPending && <Skeleton className="h-40" />}
      {settings.isError && <ErrorState description={problemMessage(settings.error)} onRetry={() => void settings.refetch()} />}
      {s && (
        <div className="flex flex-col gap-4">
          {(issue.error ?? revoke.error) && <Alert tone="error">{problemMessage(issue.error ?? revoke.error)}</Alert>}
          {secret && (
            <Alert tone="warning">
              <p className="font-semibold">Copy this secret now. It is shown only once.</p>
              <p className="mt-1">
                Add it to the Zoho webhook as the custom header <code>{s.key.header_name}</code>.
              </p>
              <div className="mt-2 flex flex-wrap items-center gap-2">
                <code aria-label="Webhook secret" className="break-all rounded bg-card px-2 py-1 text-meta">
                  {secret}
                </code>
                <Button
                  variant="secondary"
                  onClick={() =>
                    void copyText(secret).then((ok) =>
                      ok ? toast.success('Secret copied', 'Paste it into the Zoho webhook header.') : toast.error('Copy failed', 'Select the secret and copy it.'),
                    )
                  }
                >
                  <Copy aria-hidden="true" width={16} height={16} />
                  Copy secret
                </Button>
              </div>
            </Alert>
          )}
          <DetailList
            items={[
              ['Status', <StatusBadge key="st" tone={s.key.active ? 'ok' : 'neutral'} label={s.key.active ? 'On' : 'Off: no secret'} />],
              ['Webhook URL', <code key="u" className="break-all text-meta">{url}</code>],
              ['Method', s.method],
              ['Secret header', <code key="h" className="text-meta">{s.key.header_name}</code>],
              ...(s.key.active
                ? ([
                    ['Secret', `…${s.key.token_hint ?? ''} (created ${formatDateTime(s.key.created_at)}${s.key.created_by_name ? ` by ${s.key.created_by_name}` : ''})`],
                    ['Last call', s.key.last_used_at ? formatDateTime(s.key.last_used_at) : 'Not called yet'],
                  ] as Array<[string, string]>)
                : []),
            ]}
          />
          <details className="text-body">
            <summary className="cursor-pointer text-button text-ink">How to set up the webhook in Zoho People</summary>
            <ol className="mt-2 list-decimal pl-5 text-body text-ink-secondary">
              <li>In Zoho People, open Settings → Automation → Webhooks and add a webhook for the Employee form.</li>
              <li>
                Set the URL to the webhook URL above and the method to POST. Zoho must be able to reach it over the internet (HTTPS); a local address
                such as 127.0.0.1 will not work.
              </li>
              <li>
                Add a custom header named <code>{s.key.header_name}</code> with the secret. Never put the secret in the URL.
              </li>
              <li>Add these parameters, then attach the webhook to a workflow on employee create or edit:</li>
            </ol>
            <ul className="mt-2 flex flex-col gap-1 pl-5">
              {s.parameters.map((p) => (
                <li key={p.name} className="text-body text-ink-secondary">
                  <code className="text-ink">{p.name}</code> {p.required ? '(required)' : '(optional)'}: {p.help}
                </li>
              ))}
            </ul>
            <p className="mt-2 text-meta text-ink-secondary">
              Only the employee ID is used. VerifyAI reads the employee from Zoho People again, so other data in the webhook is ignored. A candidate with
              the same email is never linked automatically: HR confirms it under Import from Zoho.
            </p>
          </details>
          <div>
            <h3 className="mb-2 text-button text-ink">Recent webhook calls</h3>
            {events.isPending && <Skeleton className="h-16" />}
            {events.isError && <ErrorState description={problemMessage(events.error)} onRetry={() => void events.refetch()} />}
            {events.isSuccess && events.data.length === 0 && <EmptyState title="No calls yet" description="Calls from Zoho People appear here." />}
            {events.isSuccess && events.data.length > 0 && (
              <DataTable caption="Recent Zoho People webhook calls" rows={events.data} rowKey={(e) => e.id} columns={EVENT_COLUMNS} />
            )}
          </div>
        </div>
      )}
      <ConfirmDialog
        open={confirm !== null}
        onOpenChange={(o) => !o && setConfirm(null)}
        title={confirm === 'revoke' ? 'Turn off the webhook?' : 'Replace the webhook secret?'}
        confirmLabel={confirm === 'revoke' ? 'Turn off' : 'Replace secret'}
        busy={issue.isPending || revoke.isPending}
        onConfirm={() =>
          confirm === 'revoke'
            ? revoke.mutate(undefined, {
                onSuccess: () => {
                  setConfirm(null);
                  setSecret(null);
                  toast.success('Webhook turned off', 'Calls from Zoho People are refused until you create a new secret.');
                },
                onError: () => setConfirm(null),
              })
            : doIssue()
        }
      >
        {confirm === 'revoke'
          ? 'The current secret stops working at once. Zoho People calls are refused until you create a new secret.'
          : 'The current secret stops working at once. Update the header in the Zoho webhook with the new secret.'}
      </ConfirmDialog>
    </Card>
  );
}
