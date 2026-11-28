import { AlertTriangle, FileText, ScanLine, ShieldQuestion } from 'lucide-react';
import { useState } from 'react';
import { Link } from 'react-router-dom';
import { Alert, Card, DataTable, EmptyState, ErrorState, FilterBar, LoadingState, MetricCard, PageHeader, Select, StatusBadge, formatBytes } from '../../design-system';
import { formatDateTime } from '../../lib/format';
import { linkClass } from '../../lib/linkStyles';
import { problemMessage } from '../../lib/problems';
import { EVIDENCE_LABELS } from '../cases/presentation';
import { RESULT } from '../cases/screeningPresentation';
import { useDocumentsList, type DocumentRow, type DocumentsView } from './api';
import { SearchBox } from './SearchBox';

const QUALITY: Record<string, { label: string; tone: 'ok' | 'review' | 'incomplete' | 'error' }> = {
  READABLE: { label: 'Readable', tone: 'ok' },
  LOW_QUALITY: { label: 'Low quality', tone: 'incomplete' },
  INCOMPLETE: { label: 'Pages missing', tone: 'incomplete' },
  UNREADABLE: { label: 'Unreadable', tone: 'error' },
};

function Reading({ d }: { d: DocumentRow }) {
  if (d.reading_status === null) return <StatusBadge tone="neutral" label="Not read yet" />;
  if (d.reading_status === 'FAILED') return <StatusBadge tone="error" label="Reading failed" />;
  const q = QUALITY[d.reading_quality ?? ''];
  return q ? <StatusBadge tone={q.tone} label={q.label} /> : <StatusBadge tone="neutral" label={d.reading_status.toLowerCase()} />;
}

function Screening({ d }: { d: DocumentRow }) {
  if (!d.screening_result) return <StatusBadge tone="neutral" label="Not screened yet" />;
  const r = RESULT[d.screening_result];
  return (
    <span className="flex flex-col items-start gap-1">
      <StatusBadge tone={r.tone} label={r.label} />
      {d.screening_indicators > 0 && (
        <span className="text-meta text-ink-secondary">
          {d.screening_indicators} indicator{d.screening_indicators === 1 ? '' : 's'} to review
        </span>
      )}
    </span>
  );
}

const TYPE_OPTIONS = Object.entries(EVIDENCE_LABELS).map(([value, label]) => ({ value, label }));

/** Every candidate document across cases: reading quality and automated screening at a glance. */
export function DocumentsListPage() {
  const [view, setView] = useState<DocumentsView>('all');
  const [documentType, setDocumentType] = useState('');
  const [q, setQ] = useState('');
  const list = useDocumentsList({ view, document_type: documentType, q });
  const s = list.data?.summary;

  return (
    <>
      <PageHeader title="Documents" description="Candidate-provided documents across all cases: reading quality and automated screening for human review." />
      <section aria-label="Document metrics" className="mb-6 grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <MetricCard label="Current documents" value={s?.total} description="Latest version of each uploaded document." icon={FileText} loading={list.isPending} />
        <MetricCard
          label="Screening indicators"
          value={s?.needs_attention}
          description="Automated checks found something a person should look at."
          icon={AlertTriangle}
          accent="review"
          loading={list.isPending}
        />
        <MetricCard label="Reading issues" value={s?.reading_issues} description="Low quality, missing pages or unreadable." icon={ScanLine} accent="incomplete" loading={list.isPending} />
        <MetricCard label="Not screened yet" value={s?.not_screened} description="Screening runs after a document is read." icon={ShieldQuestion} loading={list.isPending} />
      </section>
      <Alert tone="info" className="mb-4">
        Screening results are indicators for a person to review. They never state that a document is authentic or altered.
      </Alert>
      <Card>
        <div className="mb-4 flex flex-col gap-3">
          <FilterBar<DocumentsView>
            label="Show documents"
            value={view}
            onChange={setView}
            options={[
              { value: 'all', label: 'All', count: s?.total },
              { value: 'attention', label: 'Needs attention', count: s?.needs_attention },
              { value: 'reading', label: 'Reading issues', count: s?.reading_issues },
              { value: 'not_screened', label: 'Not screened', count: s?.not_screened },
            ]}
          />
          <div className="flex flex-wrap items-end gap-3">
            <Select label="Document type" className="w-60" placeholder="All types" options={TYPE_OPTIONS} value={documentType} onChange={(e) => setDocumentType(e.target.value)} />
            <SearchBox id="document-search" label="Search documents" placeholder="Case ID, candidate or file name" onSearch={setQ} />
          </div>
        </div>
        {list.isPending && <LoadingState compact label="Loading documents" />}
        {list.isError && <ErrorState description={problemMessage(list.error)} onRetry={() => void list.refetch()} />}
        {list.isSuccess && list.data.items.length === 0 && (
          <EmptyState
            title="No documents found"
            description={view !== 'all' || documentType || q ? 'Try different filters.' : 'Documents appear here when candidates upload them.'}
          />
        )}
        {list.isSuccess && list.data.items.length > 0 && (
          <DataTable
            caption="Candidate documents"
            rows={list.data.items}
            rowKey={(d) => d.document_id}
            columns={[
              {
                key: 'doc',
                header: 'Document',
                className: 'min-w-[13rem] px-3 py-3 align-middle',
                render: (d) => (
                  <span>
                    <span className="font-semibold">{d.document_label}</span>
                    <span className="block break-all text-meta text-ink-secondary">
                      {d.filename} · {formatBytes(d.size_bytes)}
                      {d.version_no > 1 ? ` · version ${d.version_no}` : ''}
                    </span>
                  </span>
                ),
              },
              {
                key: 'case',
                header: 'Candidate / case',
                render: (d) => (
                  <span>
                    {d.candidate_name}
                    <span className="block">
                      <Link to={`/cases/${d.case_id}?tab=documents`} className={linkClass} aria-label={`Open documents of ${d.case_reference}`}>
                        {d.case_reference}
                      </Link>
                    </span>
                  </span>
                ),
              },
              {
                key: 'uploaded',
                nowrap: true,
                header: 'Uploaded',
                render: (d) => (
                  <span>
                    {formatDateTime(d.uploaded_at)}
                    <span className="block text-meta text-ink-secondary">by {d.uploaded_by === 'CANDIDATE' ? 'the candidate' : 'staff'}</span>
                  </span>
                ),
              },
              {
                key: 'scan',
                nowrap: true,
                header: 'Malware scan',
                render: (d) =>
                  d.scan === 'DEVELOPMENT_SCANNER' ? <StatusBadge tone="neutral" label="Test scanner only" /> : <StatusBadge tone="ok" label="No threat reported" />,
              },
              { key: 'reading', nowrap: true, header: 'Reading', render: (d) => <Reading d={d} /> },
              { key: 'screening', header: 'Automated screening', render: (d) => <Screening d={d} /> },
            ]}
          />
        )}
      </Card>
    </>
  );
}
