import type { ReactNode } from 'react';
import { cn } from '../lib/cn';

export function Card({
  title,
  description,
  actions,
  children,
  className,
}: {
  title?: string;
  description?: string;
  actions?: ReactNode;
  children: ReactNode;
  className?: string;
}) {
  return (
    <section className={cn('rounded-lg border border-border bg-card p-6 shadow-card', className)}>
      {(title || actions) && (
        <header className="mb-4 flex flex-wrap items-start justify-between gap-2">
          <div>
            {title && <h2 className="text-card-title text-ink">{title}</h2>}
            {description && <p className="mt-1 text-body text-ink-secondary">{description}</p>}
          </div>
          {actions}
        </header>
      )}
      {children}
    </section>
  );
}

export function PageHeader({
  title,
  description,
  actions,
}: {
  title: string;
  description?: string;
  actions?: ReactNode;
}) {
  return (
    <header className="mb-6 flex flex-wrap items-end justify-between gap-4">
      <div>
        <h1 className="text-page-title text-ink">{title}</h1>
        {description && <p className="mt-1 max-w-3xl text-body text-ink-secondary">{description}</p>}
      </div>
      {actions}
    </header>
  );
}
