import type { ReactNode } from 'react';
import { cn } from '../../../lib/cn';

/** Placeholder shown while a tab's code or data loads. */
export function TabSkeleton({ label = 'Loading section' }: { label?: string }) {
  return (
    <div role="status" aria-live="polite" className="flex flex-col gap-4">
      <span className="sr-only">{label}</span>
      {[0, 1, 2].map((i) => (
        <div key={i} aria-hidden="true" className="animate-pulse rounded-lg border border-border bg-card p-6">
          <div className="h-4 w-1/3 rounded bg-canvas" />
          <div className="mt-3 h-3 w-2/3 rounded bg-canvas" />
          <div className="mt-2 h-3 w-1/2 rounded bg-canvas" />
        </div>
      ))}
    </div>
  );
}

/** A titled block inside a tab (h2, since the case name is the page's h1). */
export function Block({
  title,
  description,
  actions,
  children,
  className,
  tone = 'default',
}: {
  title: string;
  description?: ReactNode;
  actions?: ReactNode;
  children: ReactNode;
  className?: string;
  tone?: 'default' | 'ai';
}) {
  return (
    <section
      aria-label={title}
      className={cn(
        'rounded-lg border p-5 shadow-card',
        tone === 'ai' ? 'border-ai-border bg-ai-bg' : 'border-border bg-card',
        className,
      )}
    >
      <header className="mb-3 flex flex-wrap items-start justify-between gap-2">
        <div>
          <h2 className="text-card-title text-ink">{title}</h2>
          {description && <p className="mt-0.5 text-body text-ink-secondary">{description}</p>}
        </div>
        {actions}
      </header>
      {children}
    </section>
  );
}

// FilterBar moved to the design system (shared across pages).
export { FilterBar, type FilterOption } from '../../../design-system';

/** Count tiles at the top of a tab. */
export function Stats({ label, items }: { label: string; items: Array<{ label: string; value: number; icon?: ReactNode }> }) {
  return (
    <dl aria-label={label} className="grid grid-cols-2 gap-3 lg:grid-cols-4">
      {items.map((i) => (
        <div key={i.label} className="rounded-lg border border-border bg-card px-4 py-3 shadow-card">
          <dt className="flex items-center gap-2 text-meta text-ink-secondary">
            {i.icon}
            {i.label}
          </dt>
          <dd className="mt-1 text-[24px] font-bold leading-8 text-ink">{i.value}</dd>
        </div>
      ))}
    </dl>
  );
}
