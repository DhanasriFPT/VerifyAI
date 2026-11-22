import type { ReactNode } from 'react';
import { cn } from '../lib/cn';

type Variant = 'neutral' | 'brand' | 'ai';

const variants: Record<Variant, string> = {
  neutral: 'border border-border bg-canvas text-ink-secondary',
  brand: 'bg-navy text-white',
  ai: 'border border-ai-border bg-ai-bg text-ai',
};

/** Generic label. For preliminary outcomes use PreliminaryStatusBadge instead. */
export function Badge({
  children,
  variant = 'neutral',
  icon,
  className,
}: {
  children: ReactNode;
  variant?: Variant;
  icon?: ReactNode;
  className?: string;
}) {
  return (
    <span
      className={cn(
        'inline-flex items-center gap-1 whitespace-nowrap rounded-md px-2 py-0.5 text-meta',
        variants[variant],
        className,
      )}
    >
      {icon}
      {children}
    </span>
  );
}
