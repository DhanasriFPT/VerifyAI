import {
  Briefcase,
  Download,
  Eye,
  FileText,
  GraduationCap,
  History,
  IdCard,
  Loader2,
  Landmark,
  Lock,
  ScanSearch,
  type LucideIcon,
} from 'lucide-react';
import { useQueryClient } from '@tanstack/react-query';
import { useEffect, useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  AIBadge,
  Button,
  Drawer,
  EmptyState,
  ErrorState,
  LoadingState,
  StatusBadge,
  confidenceLabel,
  formatBytes,
  type FieldReviewStatus,
  type StatusTone,
} from '../../../design-system';
import { formatDate, formatDateTime } from '../../../lib/format';
import { linkClass } from '../../../lib/linkStyles';
import { problemMessage } from '../../../lib/problems';
import { hasPermission, useMe } from '../../auth/useAuth';
import { CLASS_LABELS, useCaseIntelligence, useDocumentAnalysis, type DocumentIntelligenceSummary } from '../../review/api';
import { FilePreview } from '../../review/DocumentViewer';
import { documentContentUrl, useCaseDocuments, type CaseDetail, type EvidenceArea, type StaffDocument } from '../api';
import { useCaseScreening } from '../screeningApi';
import { DocumentChecks } from './DocumentChecks';
import { ScreeningPanel } from './ScreeningPanel';
import { documentStages } from './documentStages';
import { Block, FilterBar, TabSkeleton } from './shared';

type Category = 'all' | EvidenceArea | 'OTHER';

const CATEGORIES: Array<{ value: Category; label: string }> = [
  { value: 'all', label: 'All' },
  { value: 'IDENTITY', label: 'Identity' },
  { value: 'EMPLOYMENT', label: 'Employment' },
  { value: 'EDUCATION', label: 'Education' },
  { value: 'UAN', label: 'UAN Evidence' },
  { value: 'OTHER', label: 'Other' },
];
const KNOWN = new Set(['IDENTITY', 'EMPLOYMENT', 'EDUCATION', 'UAN']);

const AREA_ICON: Record<Category, LucideIcon> = {
  all: FileText,
  IDENTITY: IdCard,
  EMPLOYMENT: Briefcase,
  EDUCATION: GraduationCap,
  UAN: Landmark,
  OTHER: FileText,
};

/** One labelled fact in a document row. */
function Fact({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="min-w-0">
      <dt className="text-meta text-ink-secondary">{label}</dt>
      <dd className="text-body text-ink">{children}</dd>
    </div>
  );
}

function categoryOf(d: StaffDocument): Category {
  return KNOWN.has(d.area) ? d.area : 'OTHER';
}

function ocrLabel(i: DocumentIntelligenceSummary | undefined): string {
  if (!i?.analysis_status) return 'Not processed yet';
  return { COMPLETED: 'Completed', COMPLETED_WITH_ERRORS: 'Completed with errors', FAILED: 'Failed' }[i.analysis_status];
}

function extractionLabel(i: DocumentIntelligenceSummary | undefined): string {
  if (!i?.analysis_id) return 'Not started';
  if (i.fields_total === 0) return 'No fields for this type';
  return i.fields_reviewed >= i.fields_total ? 'Reviewed' : `${i.fields_reviewed} of ${i.fields_total} reviewed`;
}

const FIELD_REVIEW: Record<FieldReviewStatus, { label: string; tone: StatusTone }> = {
  PENDING: { label: 'Awaiting human review', tone: 'neutral' },
  APPROVED: { label: 'Approved by analyst', tone: 'ok' },
  EDITED: { label: 'Corrected by analyst', tone: 'ok' },
  EXTRACTION_REJECTED: { label: 'Extraction rejected', tone: 'review' },
  UNAVAILABLE: { label: 'Not in document', tone: 'incomplete' },
  AUTO_ACCEPTED: { label: 'Accepted automatically', tone: 'neutral' },
  AUTO_EXCLUDED: { label: 'Could not be read clearly', tone: 'incomplete' },
};

type Panel = { kind: 'preview' | 'extraction' | 'history'; doc: StaffDocument } | null;

function ExtractionDrawer({ caseId, doc, onClose }: { caseId: string; doc: StaffDocument; onClose: () => void }) {
  const q = useDocumentAnalysis(caseId, doc.id);
  return (
    <Drawer open onOpenChange={(o) => !o && onClose()} size="lg" title={`AI extraction: ${doc.label}`} description="Preliminary AI-assisted reading. Every value needs human review.">
      {q.isPending && <LoadingState compact label="Loading extraction" />}
      {q.isError && <ErrorState description={problemMessage(q.error)} onRetry={() => void q.refetch()} />}
      {q.isSuccess && (
        <div className="flex flex-col gap-3">
          <AIBadge label="AI-assisted preliminary review" />
          {q.data.fields.length === 0 ? (
            <EmptyState title="No fields were extracted" />
          ) : (
            <ul aria-label={`Extracted fields for ${doc.label}`} className="flex flex-col divide-y divide-border rounded-md border border-border">
              {q.data.fields.map((f) => (
                <li key={f.id} className="flex flex-wrap items-start justify-between gap-2 px-3 py-2">
                  <div className="min-w-0">
                    <p className="text-meta text-ink-secondary">{f.label}</p>
                    <p className="text-body text-ink">{f.reviewed_value ?? f.value ?? <span className="italic text-ink-secondary">Not found</span>}</p>
                    <p className="text-meta text-ink-secondary">
                      Confidence {Math.round(f.confidence * 100)}% ({confidenceLabel(f.confidence)}){f.page != null && ` · page ${f.page}`}
                    </p>
                  </div>
                  <StatusBadge tone={FIELD_REVIEW[f.review_status].tone} label={FIELD_REVIEW[f.review_status].label} />
                </li>
              ))}
            </ul>
          )}
          <Link to={`/cases/${caseId}/documents/${doc.id}/review`} className={linkClass}>
            Open extraction review<span className="sr-only"> for {doc.label}</span>
          </Link>
        </div>
      )}
    </Drawer>
  );
}

export default function DocumentsTab({ c }: { c: CaseDetail }) {
  const me = useMe().data;
  const canOpen = hasPermission(me, 'documents:read');
  const started = c.consent !== null;
  const documents = useCaseDocuments(c.id, started);
  const intel = useCaseIntelligence(c.id, canOpen && c.submitted_at !== null);
  const screening = useCaseScreening(c.id, canOpen && c.submitted_at !== null);
  const canRerun = hasPermission(me, 'reviews:manage');
  const screeningByDoc = new Map(screening.data?.documents.map((d) => [d.document_id, d]));
  const [category, setCategory] = useState<Category>('all');
  const [panel, setPanel] = useState<Panel>(null);
  const byDoc = useMemo(() => new Map(intel.data?.documents.map((d) => [d.document_id, d])), [intel.data]);
  const processing = c.status === 'AI_PROCESSING';
  const qc = useQueryClient();
  // While documents are being read, refresh every few seconds so the page never looks stuck.
  useEffect(() => {
    if (!processing) return;
    const id = window.setInterval(() => {
      void qc.invalidateQueries({ queryKey: ['cases', 'intelligence', c.id] });
      void qc.invalidateQueries({ queryKey: ['cases', 'documents', c.id] });
      void qc.invalidateQueries({ queryKey: ['cases', 'screening', c.id] });
      void qc.invalidateQueries({ queryKey: ['cases', 'detail', c.id] });
    }, 5000);
    return () => window.clearInterval(id);
  }, [processing, qc, c.id]);

  if (!started)
    return <Block title="Documents"><EmptyState title="No documents yet" description="The candidate has not started the verification." /></Block>;
  if (documents.isPending) return <TabSkeleton label="Loading documents" />;
  if (documents.isError) return <ErrorState description={problemMessage(documents.error)} onRetry={() => void documents.refetch()} />;

  const all = documents.data;
  const visible = category === 'all' ? all : all.filter((d) => categoryOf(d) === category);
  const close = () => setPanel(null);

  return (
    <div className="flex flex-col gap-4">
      {screening.data && (
        <p className="rounded-lg border border-border bg-card px-4 py-3 text-meta text-ink-secondary">
          {screening.data.disclaimer}
        </p>
      )}
      {processing && (
        <div role="status" className="flex items-start gap-3 rounded-lg border border-ai-border bg-ai-bg px-4 py-3">
          <Loader2 aria-hidden="true" width={18} height={18} className="mt-0.5 shrink-0 animate-spin text-ai" />
          <div className="text-body">
            <p className="font-semibold text-ink">Documents are being read</p>
            <p className="text-ink-secondary">Text reading and field extraction run automatically. This page updates by itself.</p>
          </div>
        </div>
      )}
      <FilterBar
        label="Filter documents by category"
        value={category}
        onChange={setCategory}
        options={CATEGORIES.map((cat) => ({
          ...cat,
          count: cat.value === 'all' ? all.length : all.filter((d) => categoryOf(d) === cat.value).length,
        })).filter((o) => o.value === 'all' || o.value === category || o.count > 0)}
      />
      {!canOpen && (
        <div className="flex items-start gap-3 rounded-lg border border-border bg-card px-4 py-3">
          <Lock aria-hidden="true" width={18} height={18} className="mt-0.5 shrink-0 text-ink-secondary" />
          <p className="text-body text-ink-secondary">
            You can see which documents were provided. Opening their contents and the AI extraction is limited to BGV
            analysts and administrators.
          </p>
        </div>
      )}
      {visible.length === 0 ? (
        <Block title="Documents">
          <EmptyState title={all.length === 0 ? 'No documents uploaded yet' : 'No documents in this category'} />
        </Block>
      ) : (
        <ul aria-label="Candidate documents" className="flex flex-col gap-3">
          {visible.map((d) => {
            const i = byDoc.get(d.id);
            const Icon = d.document_type === 'RESUME' ? FileText : AREA_ICON[categoryOf(d)];
            return (
              <li key={d.id} className="rounded-lg border border-border bg-card shadow-card transition-shadow hover:shadow-raised">
                <div className="flex flex-wrap items-center justify-between gap-3 p-4">
                  <div className="flex min-w-0 items-center gap-3">
                    <span aria-hidden="true" className="flex h-11 w-11 shrink-0 items-center justify-center rounded-lg bg-canvas text-navy">
                      <Icon width={20} height={20} />
                    </span>
                    <div className="min-w-0">
                      <h2 className="text-button text-ink">{d.label}</h2>
                      <p className="break-all text-meta text-ink-secondary">{d.current_version.original_filename}</p>
                    </div>
                  </div>
                  <div className="flex w-full flex-wrap gap-2 sm:w-auto">
                    {canOpen && (
                      <Button variant="secondary" onClick={() => setPanel({ kind: 'preview', doc: d })} aria-label={`Preview ${d.label}`}>
                        <Eye aria-hidden="true" width={16} height={16} />
                        Preview
                      </Button>
                    )}
                    {canOpen && i?.analysis_id && (
                      <Button variant="secondary" onClick={() => setPanel({ kind: 'extraction', doc: d })} aria-label={`AI extraction for ${d.label}`}>
                        <ScanSearch aria-hidden="true" width={16} height={16} />
                        AI Extraction
                      </Button>
                    )}
                    <Button variant="ghost" onClick={() => setPanel({ kind: 'history', doc: d })} aria-label={`Version history for ${d.label}`}>
                      <History aria-hidden="true" width={16} height={16} />
                      History
                    </Button>
                  </div>
                </div>
                <dl className="grid grid-cols-2 gap-x-4 gap-y-3 border-t border-border bg-canvas/50 px-4 py-3 sm:grid-cols-3 lg:grid-cols-6">
                  <Fact label="Uploaded">{formatDate(d.current_version.uploaded_at)}</Fact>
                  <Fact label="Size">{formatBytes(d.current_version.size_bytes)}</Fact>
                  <Fact label="Version">
                    {d.current_version.version_no}
                    {d.removed_at && <span className="block text-meta text-status-review">Removed by candidate</span>}
                  </Fact>
                  {canOpen && (
                    <>
                      <Fact label="AI classification">
                        {i?.classified_type
                          ? `${CLASS_LABELS[i.classified_type]}${i.classification_confidence != null ? ` · ${Math.round(i.classification_confidence * 100)}%` : ''}`
                          : '-'}
                        {i?.type_mismatch && <span className="block text-meta text-status-review">Differs from the uploaded type</span>}
                      </Fact>
                      <Fact label="OCR / reading">{ocrLabel(i)}</Fact>
                      <Fact label="Extraction">{extractionLabel(i)}</Fact>
                    </>
                  )}
                </dl>
                <DocumentChecks label={d.label} stages={documentStages(d, i, c.status, canOpen, screeningByDoc.get(d.id)?.latest)} />
                {canOpen && c.submitted_at && (
                  <ScreeningPanel caseId={c.id} documentId={d.id} label={d.label} screening={screeningByDoc.get(d.id)} canRerun={canRerun} />
                )}
              </li>
            );
          })}
        </ul>
      )}

      {panel?.kind === 'preview' && (
        <Drawer open onOpenChange={(o) => !o && close()} size="xl" title={`Preview: ${panel.doc.label}`} description={panel.doc.current_version.original_filename}>
          <div className="flex flex-col gap-3">
            <FilePreview
              url={documentContentUrl(c.id, panel.doc)}
              contentType={panel.doc.current_version.content_type}
              title={`${panel.doc.label} (version ${panel.doc.current_version.version_no})`}
            />
            <a href={documentContentUrl(c.id, panel.doc)} className={`${linkClass} inline-flex items-center gap-1`}>
              <Download aria-hidden="true" width={14} height={14} />
              Download original
            </a>
          </div>
        </Drawer>
      )}
      {panel?.kind === 'extraction' && <ExtractionDrawer caseId={c.id} doc={panel.doc} onClose={close} />}
      {panel?.kind === 'history' && (
        <Drawer open onOpenChange={(o) => !o && close()} title={`History: ${panel.doc.label}`} description="Original files are kept; replacements are stored as new versions.">
          <ol aria-label={`Versions of ${panel.doc.label}`} className="flex flex-col gap-2">
            {panel.doc.versions.map((v) => (
              <li key={v.id} className="rounded-md border border-border px-3 py-2">
                <p className="text-body font-semibold text-ink">Version {v.version_no}</p>
                <p className="break-all text-meta text-ink-secondary">
                  {v.original_filename} · {formatBytes(v.size_bytes)} · uploaded {formatDateTime(v.uploaded_at)} by{' '}
                  {v.uploaded_by_type === 'CANDIDATE' ? 'candidate' : v.uploaded_by_type.toLowerCase()}
                </p>
                {canOpen && (
                  <a href={documentContentUrl(c.id, panel.doc, v.id)} className={`${linkClass} text-meta`}>
                    Download version {v.version_no}
                  </a>
                )}
              </li>
            ))}
          </ol>
        </Drawer>
      )}
    </div>
  );
}
