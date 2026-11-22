import { AlertTriangle, Link2, Sparkles } from 'lucide-react';
import type { ReactNode } from 'react';
import { formatDateTime } from '../lib/format';

export interface EvidenceReference {
  id: string;
  label: string;
}

/**
 * AI-generated content. Always labelled as AI, always preliminary, and always shows its evidence
 * references; a missing reference is flagged rather than hidden.
 */
export function AIInsightCard({
  title,
  children,
  references,
  modelVersion,
  promptVersion,
  generatedAt,
  onReferenceClick,
}: {
  title: string;
  children: ReactNode;
  references: EvidenceReference[];
  modelVersion?: string;
  promptVersion?: string;
  generatedAt?: string;
  onReferenceClick?: (ref: EvidenceReference) => void;
}) {
  return (
    <section aria-label={`AI-generated: ${title}`} className="flex flex-col gap-3 rounded-lg border border-ai-border bg-ai-bg p-4">
      <header className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="flex items-center gap-2 text-card-title text-ink">
          <Sparkles aria-hidden="true" width={18} height={18} className="text-ai" />
          {title}
        </h3>
        <span className="rounded-md border border-ai-border bg-card px-2 py-0.5 text-meta text-ai">AI-generated</span>
      </header>

      <div className="text-body text-ink">{children}</div>

      <div>
        <p className="mb-1 text-meta text-ink-secondary">Evidence references</p>
        {references.length > 0 ? (
          <ul className="flex flex-wrap gap-2">
            {references.map((r) => (
              <li key={r.id}>
                {onReferenceClick ? (
                  <button
                    type="button"
                    onClick={() => onReferenceClick(r)}
                    className="focus-ring inline-flex items-center gap-1 rounded-md border border-ai-border bg-card px-2 py-0.5 text-meta text-ink hover:border-ai"
                  >
                    <Link2 aria-hidden="true" width={12} height={12} />
                    {r.label}
                  </button>
                ) : (
                  <span className="inline-flex items-center gap-1 rounded-md border border-ai-border bg-card px-2 py-0.5 text-meta text-ink">
                    <Link2 aria-hidden="true" width={12} height={12} />
                    {r.label}
                  </span>
                )}
              </li>
            ))}
          </ul>
        ) : (
          <p className="inline-flex items-center gap-1 text-meta text-status-review">
            <AlertTriangle aria-hidden="true" width={14} height={14} />
            No evidence references attached. Do not rely on this statement without human review.
          </p>
        )}
      </div>

      <footer className="border-t border-ai-border pt-2 text-meta text-ink-secondary">
        Preliminary AI-assisted output. It requires human review and is not authoritative verification.
        {(modelVersion || promptVersion || generatedAt) && (
          <span className="mt-1 block">
            {[
              modelVersion && `Model ${modelVersion}`,
              promptVersion && `Prompt ${promptVersion}`,
              generatedAt && formatDateTime(generatedAt, ''),
            ]
              .filter(Boolean)
              .join(' · ')}
          </span>
        )}
      </footer>
    </section>
  );
}
