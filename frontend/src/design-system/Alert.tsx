import { AlertTriangle, Info, Sparkles, XCircle, type LucideIcon } from 'lucide-react';
import type { ReactNode } from 'react';
import { cn } from '../lib/cn';

type Tone = 'info' | 'warning' | 'error' | 'ai';

const tones: Record<Tone, { className: string; icon: LucideIcon }> = {
  info: { className: 'border-status-incomplete/30 bg-status-incomplete-bg text-status-incomplete', icon: Info },
  warning: { className: 'border-status-review/30 bg-status-review-bg text-status-review', icon: AlertTriangle },
  error: { className: 'border-status-error/30 bg-status-error-bg text-status-error', icon: XCircle },
  ai: { className: 'border-ai-border bg-ai-bg text-ai', icon: Sparkles },
};

export function Alert({
  tone = 'info',
  title,
  children,
  className,
}: {
  tone?: Tone;
  title?: string;
  children?: ReactNode;
  className?: string;
}) {
  const { className: toneClass, icon: Icon } = tones[tone];
  return (
    <div
      role={tone === 'error' ? 'alert' : 'note'}
      className={cn('flex gap-3 rounded-md border p-4', toneClass, className)}
    >
      <Icon aria-hidden="true" width={20} height={20} className="mt-0.5 shrink-0" />
      <div className="text-body">
        {title && <p className="font-semibold">{title}</p>}
        {children && <div className="text-ink">{children}</div>}
      </div>
    </div>
  );
}

/** Product-boundary disclaimer shown wherever preliminary results appear. */
export function PreliminaryDisclaimer({ className }: { className?: string }) {
  return (
    <Alert tone="ai" title="Preliminary AI-assisted review only" className={className}>
      VerifyAI compares candidate-provided information and evidence and highlights items for human
      review. It does not replace government authorities, EPFO, employers, universities or
      professional BGV providers, and it does not make hiring decisions.
    </Alert>
  );
}

export function AIBadge({ label = 'AI-assisted' }: { label?: string }) {
  return (
    <span className="inline-flex items-center gap-1 rounded-md border border-ai-border bg-ai-bg px-2 py-0.5 text-meta text-ai">
      <Sparkles aria-hidden="true" width={12} height={12} />
      {label}
    </span>
  );
}
