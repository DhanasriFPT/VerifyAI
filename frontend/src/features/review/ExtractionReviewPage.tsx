import { Check, Ban, Pencil, SearchX, ScanSearch } from 'lucide-react';
import { useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import {
  AIInsightCard,
  Alert,
  Button,
  Card,
  ErrorState,
  EvidenceCard,
  Input,
  LoadingState,
  Modal,
  PageHeader,  StatusBadge,
  Textarea,
  confidenceLabel,
} from '../../design-system';
import { formatDateTime } from '../../lib/format';
import { linkClass } from '../../lib/linkStyles';
import { fieldErrors, problemMessage } from '../../lib/problems';
import {
  CLASS_LABELS,
  FLAG_LABELS,
  QUALITY_PRESENTATION,
  QUALITY_REASON_LABELS,
  useDocumentAnalysis,
  useReviewField,
  type ExtractedField,
  type ReviewAction,
} from './api';
import { DocumentViewer } from './DocumentViewer';

const ACTION_COPY: Record<Exclude<ReviewAction, 'APPROVE'>, { title: string; description: string; submit: string }> = {
  EDIT: {
    title: 'Correct the extracted value',
    description: 'Enter the value exactly as it appears in the document. The original AI value is kept.',
    submit: 'Save correction',
  },
  REJECT: {
    title: 'Reject the extracted value',
    description: 'Use this when the extracted value is wrong and the correct value cannot be read.',
    submit: 'Reject value',
  },
  UNAVAILABLE: {
    title: 'Mark as not in the document',
    description: 'Use this when the document does not contain this information.',
    submit: 'Mark unavailable',
  },
};

const ACTION_LABELS: Record<ReviewAction, string> = {
  APPROVE: 'Approved',
  EDIT: 'Corrected',
  REJECT: 'Rejected extraction',
  UNAVAILABLE: 'Marked unavailable',
};

function ReviewModal({
  caseId,
  field,
  action,
  onClose,
}: {
  caseId: string;
  field: ExtractedField;
  action: Exclude<ReviewAction, 'APPROVE'>;
  onClose: () => void;
}) {
  const review = useReviewField(caseId);
  const [value, setValue] = useState(action === 'EDIT' ? (field.reviewed_value ?? field.value ?? '') : '');
  const [reason, setReason] = useState('');
  const errors = fieldErrors(review.error);
  const copy = ACTION_COPY[action];
  return (
    <Modal
      open
      onOpenChange={(o) => !o && onClose()}
      title={`${copy.title}: ${field.label}`}
      description={copy.description}
      footer={
        <>
          <Button variant="secondary" onClick={onClose}>
            Cancel
          </Button>
          <Button
            loading={review.isPending}
            onClick={() =>
              review.mutate(
                { field, action, value: action === 'EDIT' ? value : undefined, reason },
                { onSuccess: onClose },
              )
            }
          >
            {copy.submit}
          </Button>
        </>
      }
    >
      <div className="flex flex-col gap-4">
        {review.isError && <Alert tone="error">{problemMessage(review.error)}</Alert>}
        <p className="text-body text-ink">
          Original AI value: <span className="font-semibold">{field.value ?? 'none'}</span>
        </p>
        {action === 'EDIT' && (
          <Input label="Corrected value" required maxLength={500} value={value} error={errors.value} onChange={(e) => setValue(e.target.value)} />
        )}
        <Textarea
          label="Reason"
          required
          hint="Recorded with your name and the time. Do not include identifiers in full."
          maxLength={500}
          value={reason}
          error={errors.reason}
          onChange={(e) => setReason(e.target.value)}
        />
      </div>
    </Modal>
  );
}

function FieldCard({
  field,
  documentName,
  documentType,
  canReview,
  caseId,
  onShow,
  onAction,
}: {
  field: ExtractedField;
  documentName: string;
  documentType: string;
  canReview: boolean;
  caseId: string;
  onShow: (f: ExtractedField) => void;
  onAction: (f: ExtractedField, a: Exclude<ReviewAction, 'APPROVE'>) => void;
}) {
  const approve = useReviewField(caseId);
  const shown = field.review_status === 'EDITED' ? field.reviewed_value : field.value;
  return (
    <div className="flex flex-col gap-2">
      <EvidenceCard
        fieldLabel={field.label}
        value={shown}
        documentName={documentName}
        documentType={documentType}
        page={field.page ?? undefined}
        evidenceText={field.evidence_text}
        confidence={field.value !== null ? field.confidence : null}
        reviewStatus={field.review_status}
        actions={
          <>
            {field.evidence_text && (
              <Button variant="ghost" onClick={() => onShow(field)} aria-label={`Show ${field.label} in extracted text`}>
                <ScanSearch aria-hidden="true" width={16} height={16} />
                Show source
              </Button>
            )}
            {canReview && (
              <>
                <Button
                  variant="secondary"
                  disabled={field.value === null}
                  loading={approve.isPending}
                  aria-label={`Approve ${field.label}`}
                  onClick={() => approve.mutate({ field, action: 'APPROVE' })}
                >
                  <Check aria-hidden="true" width={16} height={16} />
                  Approve
                </Button>
                <Button variant="secondary" aria-label={`Edit ${field.label}`} onClick={() => onAction(field, 'EDIT')}>
                  <Pencil aria-hidden="true" width={16} height={16} />
                  Edit
                </Button>
                <Button variant="secondary" aria-label={`Reject ${field.label}`} onClick={() => onAction(field, 'REJECT')}>
                  <Ban aria-hidden="true" width={16} height={16} />
                  Reject
                </Button>
                <Button variant="secondary" aria-label={`Mark ${field.label} unavailable`} onClick={() => onAction(field, 'UNAVAILABLE')}>
                  <SearchX aria-hidden="true" width={16} height={16} />
                  Unavailable
                </Button>
              </>
            )}
          </>
        }
      />
      {approve.isError && <Alert tone="error">{problemMessage(approve.error)}</Alert>}
      {field.value !== null && field.confidence < 0.7 && (
        <p className="text-meta text-status-review">
          {confidenceLabel(field.confidence)} confidence: check this value against the document.
        </p>
      )}
      {field.flags.filter((f) => FLAG_LABELS[f]).map((f) => (
        <p key={f} className="text-meta text-ink-secondary">
          {FLAG_LABELS[f]}
        </p>
      ))}
      {field.review_status === 'EDITED' && (
        <p className="text-meta text-ink-secondary">Original AI value: {field.value ?? 'none'}</p>
      )}
      {field.history.length > 0 && (
        <details className="rounded-md border border-border bg-card px-3 py-2">
          <summary className="cursor-pointer text-meta text-ink">
            Review history ({field.history.length})<span className="sr-only"> for {field.label}</span>
          </summary>
          <ol aria-label={`${field.label} review history`} className="mt-2 flex flex-col gap-2">
            {field.history.map((h) => (
              <li key={h.id} className="text-meta text-ink">
                <span className="font-semibold">{ACTION_LABELS[h.action]}</span> by {h.reviewer_name ?? 'unknown reviewer'} ·{' '}
                {formatDateTime(h.created_at)}
                <span className="block text-ink-secondary">
                  AI value: {h.original_ai_value ?? 'none'}
                  {h.action === 'EDIT' && ` · Corrected to: ${h.corrected_value ?? 'none'}`}
                  {h.reason && ` · Reason: ${h.reason}`}
                </span>
              </li>
            ))}
          </ol>
        </details>
      )}
    </div>
  );
}

export function ExtractionReviewPage() {
  const { caseId = '', documentId = '' } = useParams();
  const detail = useDocumentAnalysis(caseId, documentId);
  const [tab, setTab] = useState('document');
  const [selected, setSelected] = useState<ExtractedField | null>(null);
  const [dialog, setDialog] = useState<{ field: ExtractedField; action: Exclude<ReviewAction, 'APPROVE'> } | null>(null);

  if (detail.isPending) return <LoadingState label="Loading extraction results" />;
  if (detail.isError)
    return <ErrorState title="Results unavailable" description={problemMessage(detail.error)} onRetry={() => void detail.refetch()} />;
  const d = detail.data;
  const a = d.analysis;
  const fileUrl = `/api/v1/cases/${caseId}/documents/${d.document.id}/versions/${d.document.version_id}/content`;
  const reviewed = d.fields.filter((f) => f.review_status !== 'PENDING').length;
  // Re-resolve the dialog field from fresh data so its version is current.
  const dialogField = dialog ? (d.fields.find((f) => f.id === dialog.field.id) ?? dialog.field) : null;

  return (
    <>
      <PageHeader
        title={`Review extraction: ${d.document.label}`}
        description={`${d.document.original_filename} · version ${d.document.version_no}`}
        actions={
          <Link to={`/cases/${caseId}`} className={linkClass}>
            Back to case
          </Link>
        }
      />      {!d.can_review && (
        <Alert tone="info" className="mb-4">
          You can view these results. Only the case's assigned analyst or an administrator can record review decisions,
          and only while the case is in extraction review.
        </Alert>
      )}
      {!a ? (
        <Card title="Not analysed yet">
          <p className="text-body text-ink-secondary">This document has not been processed yet.</p>
        </Card>
      ) : (
        <>
          {a.type_mismatch && (
            <Alert tone="warning" title="Document type differs from what was uploaded" className="mb-4">
              Uploaded as {CLASS_LABELS[a.declared_type]}, but the text reads like {CLASS_LABELS[a.classified_type].toLowerCase()}.
              Check the document before relying on the extracted fields.
            </Alert>
          )}
          <h2 className="mb-2 text-card-title text-ink">Automated reading</h2>
          <AIInsightCard
            title="Document reading summary"
            references={d.pages.map((p) => ({ id: String(p.page_no), label: `Page ${p.page_no}` }))}
            onReferenceClick={() => setTab('text')}
            modelVersion={`${a.provider}:${a.model_id}`}
            promptVersion={Object.values(a.prompt_versions).join(', ')}
            generatedAt={a.created_at}
          >
            <div className="flex flex-col gap-2">
              <div className="flex flex-wrap items-center gap-2">
                <span>Quality:</span>
                <StatusBadge tone={QUALITY_PRESENTATION[a.quality].tone} label={QUALITY_PRESENTATION[a.quality].label} />
                <span>
                  ({confidenceLabel(a.quality_confidence)} confidence)
                  {a.quality_reasons.length > 0 && ` · ${a.quality_reasons.map((r) => QUALITY_REASON_LABELS[r] ?? r).join(', ')}`}
                </span>
              </div>
              <p>
                Reads like: <span className="font-semibold">{CLASS_LABELS[a.classified_type]}</span> ({confidenceLabel(a.classification_confidence)}{' '}
                confidence). {a.classification_rationale}
              </p>
              <p className="text-meta text-ink-secondary">
                Text: {a.ocr_status === 'OK' ? `${a.page_count} page(s), language ${a.ocr_language}` : a.quality_summary} · Fields reviewed{' '}
                {reviewed} of {d.fields.length}
              </p>
              {a.errors.length > 0 && <p className="text-meta text-status-review">Some automated steps were unavailable; review every field.</p>}
            </div>
          </AIInsightCard>

          <div className="mt-6 grid gap-6 lg:grid-cols-2">
            <div className="lg:sticky lg:top-4 lg:self-start">
              <h2 className="mb-2 text-card-title text-ink">Document</h2>
              <DocumentViewer
                fileUrl={fileUrl}
                contentType={d.document.content_type}
                title={`${d.document.label}: ${d.document.original_filename}`}
                pages={d.pages}
                selected={selected}
                tab={tab}
                onTabChange={setTab}
              />
            </div>
            <section aria-labelledby="fields-heading" className="flex flex-col gap-4">
              <h2 id="fields-heading" className="text-card-title text-ink">
                Extracted fields
              </h2>
              {d.fields.length === 0 && <p className="text-body text-ink-secondary">No fields are extracted for this type of document.</p>}
              {d.fields.map((f) => (
                <FieldCard
                  key={f.id}
                  field={f}
                  caseId={caseId}
                  documentName={d.document.original_filename}
                  documentType={d.document.label}
                  canReview={d.can_review}
                  onShow={(field) => {
                    setSelected(field);
                    setTab('text');
                  }}
                  onAction={(field, action) => setDialog({ field, action })}
                />
              ))}
            </section>
          </div>
        </>
      )}
      {dialog && dialogField && (
        <ReviewModal caseId={caseId} field={dialogField} action={dialog.action} onClose={() => setDialog(null)} />
      )}
    </>
  );
}
