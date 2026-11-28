import { Archive, CopyPlus } from 'lucide-react';
import { useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { Alert, Button, Card, ConfirmDialog, DataTable, ErrorState, PageHeader, Skeleton, useToast, type Column } from '../../design-system';
import { formatDateTime } from '../../lib/format';
import { problemMessage } from '../../lib/problems';
import { hasPermission, useMe } from '../auth/useAuth';
import { KIND_STYLE, REGION_KIND_LABEL, useRetireTemplate, useTemplate, type Template } from './api';
import { RegionCanvas } from './RegionCanvas';
import { TEMPLATE_PURPOSE, TemplateStatusBadge } from './TemplatesPage';

function Detail({ term, children }: { term: string; children: React.ReactNode }) {
  return (
    <>
      <dt className="text-meta text-ink-secondary">{term}</dt>
      <dd className="text-body text-ink">{children}</dd>
    </>
  );
}

export function TemplateDetailPage() {
  const { templateId } = useParams();
  const me = useMe();
  const canManage = hasPermission(me.data, 'templates:manage');
  const template = useTemplate(templateId);
  const retire = useRetireTemplate();
  const toast = useToast();
  const [confirm, setConfirm] = useState(false);
  const [selected, setSelected] = useState<number | null>(null);

  if (template.isPending) return <Skeleton lines={6} label="Loading template" />;
  if (template.isError) return <ErrorState description={problemMessage(template.error)} onRetry={() => void template.refetch()} />;
  const t = template.data;

  const versionColumns: Column<Template>[] = [
    {
      key: 'v',
      header: 'Version',
      render: (v) =>
        v.id === t.id ? (
          <span className="font-semibold">v{v.version_no} (shown)</span>
        ) : (
          <Link to={`/templates/${v.id}`} className="focus-ring rounded-sm font-semibold text-blue hover:underline">
            v{v.version_no}
          </Link>
        ),
    },
    {
      key: 's',
      header: 'Status',
      render: (v) => <TemplateStatusBadge status={v.status} />,
    },
    {
      key: 'a',
      header: 'Areas / labels',
      render: (v) => `${v.regions.length} / ${v.expected_labels.length}`,
    },
    {
      key: 'c',
      header: 'Added',
      render: (v) => `${formatDateTime(v.created_at)}${v.created_by_name ? ` by ${v.created_by_name}` : ''}`,
    },
    {
      key: 'r',
      header: 'Retired',
      render: (v) => (v.retired_at ? formatDateTime(v.retired_at) : '-'),
    },
  ];

  return (
    <>
      <PageHeader
        title={t.name}
        description={`${t.document_label} · version ${t.version_no}${t.issuer_name ? ` · ${t.issuer_name}` : ''}`}
        actions={
          canManage &&
          t.status === 'ACTIVE' && (
            <div className="flex flex-wrap gap-2">
              <Link
                to={`/templates/${t.id}/new-version`}
                className="focus-ring inline-flex items-center gap-2 rounded-md border border-border bg-card px-4 py-2 text-button text-ink hover:bg-canvas"
              >
                <CopyPlus aria-hidden="true" width={16} height={16} />
                New version
              </Link>
              <Button variant="secondary" onClick={() => setConfirm(true)}>
                <Archive aria-hidden="true" width={16} height={16} />
                Retire
              </Button>
            </div>
          )
        }
      />
      <div className="mb-4 flex flex-wrap items-center gap-2">
        <TemplateStatusBadge status={t.status} />
        {t.status === 'RETIRED' && (
          <span className="text-meta text-ink-secondary">Retired templates are kept for history and are no longer used by screening.</span>
        )}
      </div>
      <Alert tone="info" className="mb-4">
        {TEMPLATE_PURPOSE}
      </Alert>
      <div className="grid gap-4 lg:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
        <Card title="Reference layout" description="Select an area to see its type. Areas are compared with the same place on each document.">
          <RegionCanvas
            src={t.image_url}
            alt={`Reference page of ${t.name}, version ${t.version_no}`}
            regions={t.regions}
            selected={selected}
            onSelect={setSelected}
          />
        </Card>
        <div className="flex flex-col gap-4">
          <Card title="Details">
            <dl className="grid grid-cols-[9rem_1fr] gap-x-3 gap-y-2">
              <Detail term="Document type">{t.document_label}</Detail>
              <Detail term="Issuer named">{t.issuer_name ?? 'Not set (layout decides)'}</Detail>
              <Detail term="Source">{t.source_label}</Detail>
              {t.source_note && <Detail term="Source note">{t.source_note}</Detail>}
              <Detail term="Added">
                {formatDateTime(t.created_at)}
                {t.created_by_name ? ` by ${t.created_by_name}` : ''}
              </Detail>
              <Detail term="Fonts">{t.fonts.length ? t.fonts.join(', ') : 'Not recorded (scan or photo sample)'}</Detail>
            </dl>
          </Card>
          <Card title={`Areas (${t.regions.length})`}>
            {t.regions.length === 0 ? (
              <p className="text-body text-ink-secondary">No areas marked. Only labels and fonts are compared.</p>
            ) : (
              <ul className="flex flex-col gap-1" aria-label="Comparison areas">
                {t.regions.map((r, i) => (
                  <li key={`${r.label}-${i}`}>
                    <button
                      type="button"
                      onClick={() => setSelected(i)}
                      aria-pressed={selected === i}
                      className={`focus-ring flex w-full items-center gap-2 rounded-md px-2 py-1 text-left text-body ${selected === i ? 'bg-canvas' : ''}`}
                    >
                      <span aria-hidden="true" className={`inline-block h-3 w-3 rounded-sm border-2 ${KIND_STYLE[r.kind]}`} />
                      <span className="font-semibold text-ink">{r.label}</span>
                      <span className="text-meta text-ink-secondary">{REGION_KIND_LABEL[r.kind]}</span>
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </Card>
          <Card title={`Printed labels (${t.expected_labels.length})`}>
            {t.expected_labels.length === 0 ? (
              <p className="text-body text-ink-secondary">No labels listed.</p>
            ) : (
              <ul className="flex flex-wrap gap-2">
                {t.expected_labels.map((l) => (
                  <li key={l} className="rounded-md border border-border px-2 py-0.5 text-meta text-ink">
                    {l}
                  </li>
                ))}
              </ul>
            )}
          </Card>
        </div>
      </div>
      <div className="mt-4">
        <Card title="Versions" description="Each version is kept. Only the newest active version is used by screening.">
          <DataTable caption={`Versions of ${t.name}`} columns={versionColumns} rows={t.versions} rowKey={(v) => v.id} pageSize={0} />
        </Card>
      </div>
      <ConfirmDialog
        open={confirm}
        onOpenChange={setConfirm}
        title="Retire this template?"
        confirmLabel="Retire template"
        busy={retire.isPending}
        onConfirm={() =>
          retire.mutate(t.id, {
            onSuccess: () => {
              setConfirm(false);
              toast.success('Template retired', 'Screening no longer compares documents with it. Its history is kept.');
              void template.refetch();
            },
          })
        }
      >
        <p>
          Screening will stop using “{t.name}” (version {t.version_no}). Earlier screening results are not changed.
        </p>
        {retire.isError && <Alert tone="error">{problemMessage(retire.error)}</Alert>}
      </ConfirmDialog>
    </>
  );
}
