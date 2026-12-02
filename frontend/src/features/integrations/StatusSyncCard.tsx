import { Pencil, Send } from 'lucide-react';
import { useState } from 'react';
import { Alert, Button, Card, DataTable, ErrorState, Input, Select, Skeleton, StatusBadge, useToast, type Column } from '../../design-system';
import { formatDateTime } from '../../lib/format';
import { problemMessage } from '../../lib/problems';
import {
  canUpdateZoho,
  useSaveZohoStatusMapping,
  useZohoStatusMapping,
  useZohoStatusRun,
  type MappingTarget,
  type StatusMapping,
  type StatusRun,
  type StatusRunItem,
  type ZohoConnection,
} from './api';

/** What each BGV status sent to Zoho means. VerifyAI's own outcomes stay the three preliminary ones. */
const BGV_STATUS_MEANINGS: Array<[string, string]> = [
  ['PENDING', 'Waiting for the candidate to give consent, details or documents.'],
  ['IN_PROGRESS', 'Documents are being read and the extracted values checked.'],
  ['REVIEW_REQUIRED', 'A BGV analyst is reviewing the AI-assisted findings.'],
  ['CLEAR_PRELIMINARY', 'Report approved: no mismatch detected.'],
  ['DISCREPANCY_FOUND', 'Report approved: an analyst confirmed a difference that needs authoritative verification.'],
  ['INSUFFICIENT_INFORMATION', 'Report approved: the evidence was incomplete.'],
];

const MEANING_COLUMNS: Column<[string, string]>[] = [
  { key: 'status', header: 'BGV status sent', nowrap: true, render: ([s]) => <code className="text-meta">{s}</code> },
  { key: 'meaning', header: 'Meaning', render: ([, m]) => m },
];

/** Admin → Integrations → Zoho People: which Zoho fields receive the BGV status, and a sync run. */
export function StatusSyncCard({ c, canManage }: { c: ZohoConnection; canManage: boolean }) {
  const mapping = useZohoStatusMapping();
  const run = useZohoStatusRun();
  const [editing, setEditing] = useState(false);
  const connected = c.status === 'CONNECTED';
  const canUpdate = canUpdateZoho(c.scopes);
  const mapped = mapping.data?.version_no != null;

  return (
    <Card
      title="BGV status sync"
      description="Send each Zoho-linked case’s BGV case ID, BGV status, review status and completed date to the employee’s record in Zoho People. Nothing else is sent: no documents, OCR text, extracted values, AI reasoning or evidence."
      actions={
        canManage && mapping.data && !editing ? (
          <div className="flex flex-wrap gap-2">
            <Button variant="secondary" onClick={() => setEditing(true)}>
              <Pencil aria-hidden="true" width={16} height={16} />
              {mapped ? 'Edit status fields' : 'Choose status fields'}
            </Button>
            <Button disabled={!connected || !canUpdate || !mapped} loading={run.isPending} onClick={() => run.mutate(undefined)}>
              <Send aria-hidden="true" width={16} height={16} />
              Sync changed cases
            </Button>
          </div>
        ) : undefined
      }
    >
      <div className="flex flex-col gap-4">
        {connected && !canUpdate && (
          <Alert tone="warning">
            The Zoho connection can only read records. To send statuses, add <code>ZOHOPEOPLE.forms.UPDATE</code> to <code>ZOHO_SCOPES</code> on the server
            (for example <code>ZOHOPEOPLE.forms.READ,ZOHOPEOPLE.forms.UPDATE</code>), then connect Zoho People again.
          </Alert>
        )}
        {mapping.isPending && <Skeleton className="h-40" />}
        {mapping.isError && <ErrorState description={problemMessage(mapping.error)} onRetry={() => void mapping.refetch()} />}
        {mapping.data && !editing && <StatusFieldTable m={mapping.data} />}
        {mapping.data && editing && <StatusFieldForm m={mapping.data} onDone={() => setEditing(false)} />}
        {run.isError && <Alert tone="error">{problemMessage(run.error)}</Alert>}
        {run.data && <RunResult r={run.data} />}
        <details className="text-body">
          <summary className="cursor-pointer text-button text-ink">What the BGV statuses mean</summary>
          <p className="my-2 text-meta text-ink-secondary">
            Every status is an AI-assisted preliminary BGV result after human review, never an official verification.
          </p>
          <DataTable caption="BGV statuses sent to Zoho People" rows={BGV_STATUS_MEANINGS} rowKey={([s]) => s} columns={MEANING_COLUMNS} />
        </details>
      </div>
    </Card>
  );
}

function StatusFieldTable({ m }: { m: StatusMapping }) {
  const columns: Column<MappingTarget>[] = [
    {
      key: 'value',
      header: 'Value sent',
      render: (t) => (
        <span>
          {t.label}
          {!t.required && <span className="text-meta text-ink-secondary"> (optional)</span>}
        </span>
      ),
    },
    {
      key: 'field',
      header: 'Zoho People field',
      render: (t) => (m.fields[t.key] ? <code className="text-meta">{m.fields[t.key]}</code> : <span className="text-meta text-ink-secondary">Not sent</span>),
    },
  ];
  return (
    <div className="flex flex-col gap-3">
      {m.version_no === null ? (
        <Alert tone="info">
          Status sync is off. Add fields for these values to the Employee form in Zoho People, then choose them here. VerifyAI does not guess Zoho field
          names.
        </Alert>
      ) : (
        <p className="text-meta text-ink-secondary">
          Version {m.version_no}
          {m.updated_by_name ? `, saved by ${m.updated_by_name}` : ''}
          {m.updated_at ? ` on ${formatDateTime(m.updated_at)}` : ''}. Completed dates are sent in the {m.date_format} format.
        </p>
      )}
      <DataTable caption="Zoho People fields for the BGV status" rows={m.targets} rowKey={(t) => t.key} columns={columns} />
    </div>
  );
}

function StatusFieldForm({ m, onDone }: { m: StatusMapping; onDone: () => void }) {
  const [fields, setFields] = useState<Record<string, string>>({ ...m.fields });
  const [dateFormat, setDateFormat] = useState(m.date_format);
  const save = useSaveZohoStatusMapping();
  const toast = useToast();
  return (
    <form
      className="flex flex-col gap-4"
      onSubmit={(e) => {
        e.preventDefault();
        save.mutate(
          { fields, date_format: dateFormat },
          {
            onSuccess: (r) => {
              toast.success('Status fields saved', `Version ${r.version_no}. Status syncs use them from now on.`);
              onDone();
            },
          },
        );
      }}
    >
      <p className="text-meta text-ink-secondary">
        Enter the label name of each field on the Employee form in Zoho People. Each value needs its own field.
      </p>
      <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
        {m.targets.map((t) => (
          <Input
            key={t.key}
            id={`status-${t.key}`}
            label={t.label}
            required={t.required}
            hint={t.help || undefined}
            autoComplete="off"
            maxLength={100}
            value={fields[t.key] ?? ''}
            onChange={(e) => setFields((f) => ({ ...f, [t.key]: e.target.value }))}
          />
        ))}
        <Select
          id="status-date-format"
          label="Date format for the completed date"
          options={m.date_formats.map((f) => ({ value: f, label: f }))}
          value={dateFormat}
          onChange={(e) => setDateFormat(e.target.value)}
        />
      </div>
      {save.isError && <Alert tone="error">{problemMessage(save.error)}</Alert>}
      <div className="flex gap-2">
        <Button type="submit" loading={save.isPending}>
          Save status fields
        </Button>
        <Button type="button" variant="ghost" onClick={onDone} disabled={save.isPending}>
          Cancel
        </Button>
      </div>
    </form>
  );
}

const RUN_COLUMNS: Column<StatusRunItem>[] = [
  { key: 'case', header: 'Case', nowrap: true, render: (i) => i.case_reference },
  {
    key: 'result',
    header: 'Result',
    nowrap: true,
    render: (i) => <StatusBadge tone={i.result === 'SENT' ? 'ok' : 'error'} label={i.result === 'SENT' ? 'Sent' : 'Not sent'} />,
  },
  { key: 'status', header: 'BGV status', render: (i) => <code className="text-meta">{i.bgv_status ?? '-'}</code> },
  { key: 'details', header: 'Details', render: (i) => <span className="text-meta">{i.error ?? i.review_status ?? ''}</span> },
];

function RunResult({ r }: { r: StatusRun }) {
  const s = r.summary;
  return (
    <div className="flex flex-col gap-3">
      <Alert tone={r.stopped_early || s.failed ? 'warning' : 'info'}>
        <p>{r.message}</p>
        <p className="mt-1 text-meta">
          Checked {s.checked} · sent {s.sent} · already up to date {s.unchanged} · not sent {s.failed}
          {s.remaining ? ` · still to send ${s.remaining}` : ''}
        </p>
      </Alert>
      {r.items.length > 0 && <DataTable caption="Statuses sent in this run" rows={r.items} rowKey={(i) => i.case_id} columns={RUN_COLUMNS} />}
    </div>
  );
}
