import { Inbox, XCircle } from 'lucide-react';
import type { ReactNode } from 'react';
import { Button } from './Button';

export function EmptyState({ title, description }: { title: string; description?: string }) {
  return (
    <div className="flex flex-col items-center gap-2 py-12 text-center">
      <Inbox aria-hidden="true" className="text-ink-secondary" width={32} height={32} />
      <p className="text-card-title text-ink">{title}</p>
      {description && <p className="max-w-md text-body text-ink-secondary">{description}</p>}
    </div>
  );
}

export function ErrorState({
  title = 'Something went wrong',
  description = 'The information could not be loaded. Please try again.',
  onRetry,
  children,
}: {
  title?: string;
  description?: string;
  onRetry?: () => void;
  children?: ReactNode;
}) {
  return (
    <div role="alert" className="flex flex-col items-center gap-3 py-12 text-center">
      <XCircle aria-hidden="true" className="text-status-error" width={32} height={32} />
      <p className="text-card-title text-ink">{title}</p>
      <p className="max-w-md text-body text-ink-secondary">{description}</p>
      {children}
      {onRetry && (
        <Button variant="secondary" onClick={onRetry}>
          Try again
        </Button>
      )}
    </div>
  );
}
