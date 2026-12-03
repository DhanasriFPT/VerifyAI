import { FileText } from 'lucide-react';
import type { ReactNode } from 'react';
import { Badge } from './Badge';
import { StatusBadge } from './StatusBadge';
import { confidenceLabel } from './confidence';
import type { StatusTone } from './outcomes';

export type FieldReviewStatus = 'PENDING' | 'APPROVED' | 'EDITED' | 'EXTRACTION_REJECTED' | 'UNAVAILABLE' | 'AUTO_ACCEPTED' | 'AUTO_EXCLUDED';

const REVIEW: Record<FieldReviewStatus, { label: string; tone: StatusTone }> = {
  PENDING: { label: 'Awaiting human review', tone: 'neutral' },
  APPROVED: { label: 'Approved by analyst', tone: 'ok' },
  EDITED: { label: 'Corrected by analyst', tone: 'review' },
  EXTRACTION_REJECTED: { label: 'Extraction rejected', tone: 'error' },
  UNAVAILABLE: { label: 'Not in document', tone: 'incomplete' },
  AUTO_ACCEPTED: { label: 'Accepted automatically', tone: 'neutral' },
  AUTO_EXCLUDED: { label: 'Could not be read clearly', tone: 'incomplete' },
};

/**
 * One extracted field with its source. Values are shown as text only (never HTML) and always
 * labelled as candidate-provided evidence: this is not authoritative confirmation.
 */
export function EvidenceCard({
  fieldLabel,
  value,
  documentName,
  documentType,
  page,
  evidenceText,
  confidence,
  reviewStatus,
  actions,
}: {
  fieldLabel: string;
  value: string | null;
  documentName: string;
  documentType: string;
  page?: number;
  evidenceText?: string | null;
  confidence?: number | null;
  reviewStatus: FieldReviewStatus;
  actions?: ReactNode;
}) {
  const review = REVIEW[reviewStatus];
  return (
    <article className="flex flex-col gap-3 rounded-lg border border-border bg-card p-4 shadow-card">
      <header className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <p className="text-meta text-ink-secondary">{fieldLabel}</p>
          <p className="text-card-title text-ink">
            {value ?? <span className="text-body italic text-ink-secondary">Not available in document</span>}
          </p>
        </div>
        <StatusBadge tone={review.tone} label={review.label} />
      </header>

      {evidenceText && (
        <figure className="rounded-md border-l-4 border-blue bg-canvas px-3 py-2">
          <blockquote className="text-body text-ink">&ldquo;{evidenceText}&rdquo;</blockquote>
          <figcaption className="mt-1 text-meta text-ink-secondary">Source text</figcaption>
        </figure>
      )}

      <footer className="flex flex-wrap items-center gap-2 text-meta text-ink-secondary">
        <FileText aria-hidden="true" width={14} height={14} />
        <span className="break-all">{documentName}</span>
        <span aria-hidden="true">·</span>
        <span>{documentType}</span>
        {page !== undefined && (
          <>
            <span aria-hidden="true">·</span>
            <span>Page {page}</span>
          </>
        )}
        {confidence !== undefined && confidence !== null && (
          <Badge>
            Extraction confidence: {confidenceLabel(confidence)} ({Math.round(confidence * 100)}%)
          </Badge>
        )}
        <Badge>Candidate-provided evidence</Badge>
      </footer>
      {actions && <div className="flex flex-wrap gap-2 border-t border-border pt-3">{actions}</div>}
    </article>
  );
}
