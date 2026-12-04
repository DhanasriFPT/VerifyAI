import { X } from 'lucide-react';
import type { CaseContext } from './api';

/** Shows which case the answers are about. `onRemove` is absent for candidates (always their own). */
export function ContextIndicator({ context, onRemove }: { context: CaseContext | null; onRemove?: () => void }) {
  if (!context) return <p className="text-meta text-ink-secondary">No case selected.</p>;
  return (
    <div className="flex items-center justify-between gap-2 rounded-md border border-ai-border bg-ai-bg px-3 py-1.5">
      <p className="min-w-0 break-words text-meta text-ink">
        About case <strong>{context.reference}</strong> · {context.candidate_name}
      </p>
      {onRemove && (
        <button type="button" aria-label="Remove case context" onClick={onRemove} className="focus-ring rounded-md p-1 text-ink-secondary hover:text-ink">
          <X aria-hidden="true" width={16} height={16} />
        </button>
      )}
    </div>
  );
}
