import { Loader2 } from 'lucide-react';

export function Spinner({ size = 20, label = 'Loading' }: { size?: number; label?: string }) {
  return (
    <span role={label ? 'status' : undefined} className="inline-flex items-center gap-2">
      <Loader2 aria-hidden="true" className="animate-spin" width={size} height={size} />
      {label && <span className="sr-only">{label}</span>}
    </span>
  );
}

/** Region-level loading indicator announced to assistive technology. */
export function LoadingState({ label = 'Loading', compact = false }: { label?: string; compact?: boolean }) {
  return (
    <div
      className={
        compact
          ? 'flex items-center justify-center py-8 text-ink-secondary'
          : 'flex min-h-[40vh] items-center justify-center text-ink-secondary'
      }
    >
      <Spinner size={28} label={label} />
    </div>
  );
}
