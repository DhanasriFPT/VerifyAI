import { AlertTriangle } from 'lucide-react';
import { Link } from 'react-router-dom';
import { AIBadge, Card, EmptyState, ErrorState, LoadingState, StatusBadge } from '../../design-system';
import { linkClass } from '../../lib/linkStyles';
import { CLASS_LABELS, QUALITY_PRESENTATION, useCaseIntelligence } from './api';

/** Per-document reading results and review progress, linking to the review page. */
export function DocumentIntelligenceCard({ caseId, enabled }: { caseId: string; enabled: boolean }) {
  const intel = useCaseIntelligence(caseId, enabled);
  return (
    <Card
      title="Document intelligence"
      description="Preliminary AI-assisted reading of the candidate's documents. Every field needs human review."
      actions={<AIBadge />}
      className="lg:col-span-2"
    >
      {intel.isPending && <LoadingState compact label="Loading document results" />}
      {intel.isError && <ErrorState onRetry={() => void intel.refetch()} />}
      {intel.isSuccess &&
        (intel.data.documents.length === 0 ? (
          <EmptyState title="No documents yet" />
        ) : intel.data.case_status === 'AI_PROCESSING' ? (
          <p className="text-body text-ink-secondary">Documents are being read. Refresh in a moment.</p>
        ) : (
          <ul aria-label="Document intelligence" className="flex flex-col divide-y divide-border">
            {intel.data.documents.map((d) => (
              <li key={d.document_id} className="flex flex-wrap items-center justify-between gap-3 py-3">
                <div className="min-w-0">
                  <p className="text-body font-semibold text-ink">{d.label}</p>
                  <p className="text-meta text-ink-secondary">
                    {d.original_filename}
                    {d.classified_type && ` · Reads like: ${CLASS_LABELS[d.classified_type]}`}
                    {d.analysis_id && ` · ${d.fields_reviewed} of ${d.fields_total} fields reviewed`}
                  </p>
                  {d.type_mismatch && (
                    <p className="mt-1 inline-flex items-center gap-1 text-meta text-status-review">
                      <AlertTriangle aria-hidden="true" width={14} height={14} />
                      Type differs from what was uploaded
                    </p>
                  )}
                </div>
                <div className="flex items-center gap-3">
                  {d.quality ? (
                    <StatusBadge tone={QUALITY_PRESENTATION[d.quality].tone} label={QUALITY_PRESENTATION[d.quality].label} />
                  ) : (
                    <StatusBadge tone="neutral" label="Not analysed" />
                  )}
                  {d.analysis_id && (
                    <Link to={`/cases/${caseId}/documents/${d.document_id}/review`} className={linkClass}>
                      Review extraction<span className="sr-only"> for {d.label}</span>
                    </Link>
                  )}
                </div>
              </li>
            ))}
          </ul>
        ))}
    </Card>
  );
}
