import type { LucideIcon } from 'lucide-react';
import { cn } from '../lib/cn';

type Accent = 'neutral' | 'ok' | 'review' | 'incomplete' | 'ai';

const accents: Record<Accent, string> = {
  neutral: 'bg-canvas text-navy',
  ok: 'bg-status-ok-bg text-status-ok',
  review: 'bg-status-review-bg text-status-review',
  incomplete: 'bg-status-incomplete-bg text-status-incomplete',
  ai: 'bg-ai-bg text-ai',
};

/** One labelled figure. Rendered as a definition list: term = label, definitions = value, meaning. */
export function MetricCard({
  label,
  value,
  description,
  icon: Icon,
  accent = 'neutral',
  loading = false,
}: {
  label: string;
  value: number | string | null | undefined;
  description?: string;
  icon?: LucideIcon;
  accent?: Accent;
  loading?: boolean;
}) {
  return (
    <dl className="flex h-full flex-col gap-2 rounded-lg border border-border bg-card p-4 shadow-card">
      <dt className="flex items-start justify-between gap-2 text-meta text-ink-secondary">
        {label}
        {Icon && (
          <span aria-hidden="true" className={cn('rounded-md p-1.5', accents[accent])}>
            <Icon width={18} height={18} />
          </span>
        )}
      </dt>
      <dd className="text-page-title text-ink" aria-busy={loading || undefined}>
        {loading ? <span className="inline-block h-8 w-12 animate-pulse rounded-md bg-canvas" /> : (value ?? '-')}
      </dd>
      {description && <dd className="text-meta text-ink-secondary">{description}</dd>}
    </dl>
  );
}
