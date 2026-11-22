import {
  AlertTriangle,
  CheckCircle2,
  CircleDashed,
  Info,
  Sparkles,
  XCircle,
  type LucideIcon,
} from 'lucide-react';
import { cn } from '../lib/cn';
import {
  PRELIMINARY_STATUS_PRESENTATION,
  toPreliminaryStatus,
  type PreliminaryOutcome,
  type PreliminaryStatus,
  type StatusTone,
} from './outcomes';

// Green / amber / blue / grey as approved. Every pair was contrast-checked (>= 4.5:1).
const tones: Record<StatusTone, { className: string; icon: LucideIcon }> = {
  ok: { className: 'bg-status-ok-bg text-status-ok', icon: CheckCircle2 },
  review: { className: 'bg-status-review-bg text-status-review', icon: AlertTriangle },
  incomplete: { className: 'bg-status-incomplete-bg text-status-incomplete', icon: Info },
  error: { className: 'bg-status-error-bg text-status-error', icon: XCircle },
  neutral: { className: 'border border-border bg-canvas text-ink-secondary', icon: CircleDashed },
  ai: { className: 'border border-ai-border bg-ai-bg text-ai', icon: Sparkles },
};

/** Status is always conveyed by icon + text, never colour alone. */
export function StatusBadge({ tone, label, className }: { tone: StatusTone; label: string; className?: string }) {
  const { className: toneClass, icon: Icon } = tones[tone];
  return (
    <span
      className={cn(
        'inline-flex items-center gap-1.5 whitespace-nowrap rounded-md px-2 py-1 text-meta',
        toneClass,
        className,
      )}
    >
      <Icon aria-hidden="true" width={14} height={14} />
      {label}
    </span>
  );
}

export function PreliminaryStatusBadge({ status }: { status: PreliminaryStatus }) {
  const p = PRELIMINARY_STATUS_PRESENTATION[status];
  return <StatusBadge tone={p.tone} label={p.label} />;
}

/** Accepts the API's nullable outcome; null renders as "Not started". */
export function OutcomeBadge({ outcome }: { outcome: PreliminaryOutcome | null | undefined }) {
  return <PreliminaryStatusBadge status={toPreliminaryStatus(outcome)} />;
}
