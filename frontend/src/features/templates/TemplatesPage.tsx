import { Plus } from 'lucide-react';
import { useState } from 'react';
import { Link } from 'react-router-dom';
import { Alert, Checkbox, DataTable, EmptyState, ErrorState, PageHeader, Skeleton, StatusBadge, type Column } from '../../design-system';
import { formatDateTime } from '../../lib/format';
import { problemMessage } from '../../lib/problems';
import { hasPermission, useMe } from '../auth/useAuth';
import { useTemplates, type Template } from './api';

export const TEMPLATE_PURPOSE =
  'Reference templates are your organisation’s own samples. VerifyAI compares a document’s layout areas, printed labels, code position and fonts with them. A difference is a prompt for human review; consistency does not show that a document is authentic.';

export function TemplateStatusBadge({ status }: { status: Template['status'] }) {
  return status === 'ACTIVE' ? <StatusBadge tone="ok" label="Active" /> : <StatusBadge tone="neutral" label="Retired" />;
}

export function TemplatesPage() {
  const me = useMe();
  const canManage = hasPermission(me.data, 'templates:manage');
  const [showRetired, setShowRetired] = useState(false);
  const templates = useTemplates(showRetired);

  const columns: Column<Template>[] = [
    {
      key: 'name',
      header: 'Template',
      render: (t) => (
        <div>
          <Link to={`/templates/${t.id}`} className="focus-ring rounded-sm font-semibold text-blue underline-offset-2 hover:underline">
            {t.name}
          </Link>
          {t.issuer_name && <p className="text-meta text-ink-secondary">{t.issuer_name}</p>}
        </div>
      ),
    },
    { key: 'type', header: 'Document type', render: (t) => t.document_label },
    {
      key: 'version',
      header: 'Version',
      nowrap: true,
      render: (t) => `v${t.version_no}${t.version_count > 1 ? ` (${t.version_count} versions)` : ''}`,
    },
    {
      key: 'areas',
      header: 'Areas / labels',
      nowrap: true,
      render: (t) => `${t.regions.length} / ${t.expected_labels.length}`,
    },
    {
      key: 'source',
      header: 'Source',
      render: (t) => <span className="text-meta">{t.source_label}</span>,
    },
    {
      key: 'status',
      header: 'Status',
      render: (t) => <TemplateStatusBadge status={t.status} />,
    },
    {
      key: 'added',
      header: 'Added',
      render: (t) => (
        <span className="text-meta">
          {formatDateTime(t.created_at)}
          {t.created_by_name ? ` by ${t.created_by_name}` : ''}
        </span>
      ),
    },
  ];

  return (
    <>
      <PageHeader
        title="Reference Templates"
        description="Internal reference layouts used by document screening."
        actions={
          canManage && (
            <Link to="/templates/new" className="focus-ring inline-flex items-center gap-2 rounded-md bg-navy px-4 py-2 text-button text-white hover:bg-blue">
              <Plus aria-hidden="true" width={16} height={16} />
              Add template
            </Link>
          )
        }
      />
      <Alert tone="info" className="mb-4">
        {TEMPLATE_PURPOSE} Templates are never obtained from government websites or systems.
      </Alert>
      <div className="mb-3">
        <Checkbox label="Show retired templates" checked={showRetired} onChange={(e) => setShowRetired(e.currentTarget.checked)} />
      </div>
      {templates.isPending && <Skeleton lines={4} label="Loading templates" />}
      {templates.isError && <ErrorState description={problemMessage(templates.error)} onRetry={() => void templates.refetch()} />}
      {templates.data &&
        (templates.data.length === 0 ? (
          <EmptyState
            title="No reference templates yet"
            description={
              canManage
                ? 'Add a sample from your organisation (Add template) to compare document layouts during screening.'
                : 'An administrator or BGV analyst can add reference templates.'
            }
          />
        ) : (
          <DataTable caption="Reference templates" columns={columns} rows={templates.data} rowKey={(t) => t.id} />
        ))}
      {!canManage && (
        <p className="mt-3 text-meta text-ink-secondary">You can view templates. Adding and retiring them is done by administrators and BGV analysts.</p>
      )}
    </>
  );
}
