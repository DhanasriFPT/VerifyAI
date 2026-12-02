import { Download, Pencil } from 'lucide-react';
import { useState } from 'react';
import { Alert, Button, Card, DataTable, ErrorState, Input, Select, Skeleton, useToast, type Column } from '../../design-system';
import { formatDateTime } from '../../lib/format';
import { problemMessage } from '../../lib/problems';
import { useSaveZohoMapping, useZohoFieldNames, useZohoMapping, type FieldMapping, type MappingTarget } from './api';

/** Zoho field name -> VerifyAI candidate field. Defaults are suggestions; admins confirm them. */
export function FieldMappingCard({ canManage, connected }: { canManage: boolean; connected: boolean }) {
  const mapping = useZohoMapping();
  const [editing, setEditing] = useState(false);

  return (
    <Card
      title="Field mapping"
      description="Which Zoho People field fills each VerifyAI candidate field. Zoho field names differ between organisations, so check them before importing."
      actions={
        canManage && mapping.data && !editing ? (
          <Button variant="secondary" onClick={() => setEditing(true)}>
            <Pencil aria-hidden="true" width={16} height={16} />
            Edit mapping
          </Button>
        ) : undefined
      }
    >
      {mapping.isPending && <Skeleton className="h-40" />}
      {mapping.isError && <ErrorState description={problemMessage(mapping.error)} onRetry={() => void mapping.refetch()} />}
      {mapping.data && !editing && <MappingTable m={mapping.data} />}
      {mapping.data && editing && <MappingForm m={mapping.data} connected={connected} onDone={() => setEditing(false)} />}
    </Card>
  );
}

function MappingTable({ m }: { m: FieldMapping }) {
  const columns: Column<MappingTarget>[] = [
    {
      key: 'target',
      header: 'VerifyAI field',
      render: (t) => (
        <span>
          {t.label}
          {t.required && <span className="text-meta text-ink-secondary"> (required)</span>}
        </span>
      ),
    },
    {
      key: 'source',
      header: 'Zoho People field',
      render: (t) => (m.fields[t.key] ? <code className="text-meta">{m.fields[t.key]}</code> : <span className="text-meta text-ink-secondary">Not mapped</span>),
    },
  ];
  return (
    <div className="flex flex-col gap-3">
      {m.version_no === null ? (
        <Alert tone="warning">
          These are suggested Zoho field names, not yet confirmed for your organisation. An administrator should check them against your Zoho People fields
          and save the mapping.
        </Alert>
      ) : (
        <p className="text-meta text-ink-secondary">
          Version {m.version_no}
          {m.updated_by_name ? `, saved by ${m.updated_by_name}` : ''}
          {m.updated_at ? ` on ${formatDateTime(m.updated_at)}` : ''}. Dates are read in the {m.date_format} format.
        </p>
      )}
      <DataTable caption="Zoho People field mapping" rows={m.targets} rowKey={(t) => t.key} columns={columns} />
    </div>
  );
}

function MappingForm({ m, connected, onDone }: { m: FieldMapping; connected: boolean; onDone: () => void }) {
  const [fields, setFields] = useState<Record<string, string>>({ ...m.fields });
  const [dateFormat, setDateFormat] = useState(m.date_format);
  const save = useSaveZohoMapping();
  const names = useZohoFieldNames();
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
              toast.success('Field mapping saved', `Version ${r.version_no}. Previews and imports use it from now on.`);
              onDone();
            },
          },
        );
      }}
    >
      <div className="flex flex-wrap items-center gap-3">
        <Button type="button" variant="secondary" disabled={!connected} loading={names.isPending} onClick={() => names.mutate()}>
          <Download aria-hidden="true" width={16} height={16} />
          Load field names from Zoho
        </Button>
        <span className="text-meta text-ink-secondary">
          {names.data
            ? `${names.data.length} Zoho fields found. Pick them from the suggestions in each box.`
            : connected
              ? 'Reads field names (not values) from a few Zoho employee records.'
              : 'Connect Zoho People to load its field names.'}
        </span>
      </div>
      {names.isError && <Alert tone="error">{problemMessage(names.error)}</Alert>}
      <datalist id="zoho-field-names">
        {(names.data ?? []).map((n) => (
          <option key={n} value={n} />
        ))}
      </datalist>
      <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
        {m.targets.map((t) => (
          <Input
            key={t.key}
            id={`map-${t.key}`}
            label={t.label}
            required={t.required}
            hint={t.help || undefined}
            list="zoho-field-names"
            autoComplete="off"
            maxLength={100}
            value={fields[t.key] ?? ''}
            onChange={(e) => setFields((f) => ({ ...f, [t.key]: e.target.value }))}
          />
        ))}
        <Select
          id="map-date-format"
          label="Date format used in Zoho"
          options={m.date_formats.map((f) => ({ value: f, label: f }))}
          value={dateFormat}
          onChange={(e) => setDateFormat(e.target.value)}
        />
      </div>
      {save.isError && <Alert tone="error">{problemMessage(save.error)}</Alert>}
      <div className="flex gap-2">
        <Button type="submit" loading={save.isPending}>
          Save mapping
        </Button>
        <Button type="button" variant="ghost" onClick={onDone} disabled={save.isPending}>
          Cancel
        </Button>
      </div>
    </form>
  );
}
