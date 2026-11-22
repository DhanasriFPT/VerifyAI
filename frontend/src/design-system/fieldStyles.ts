import { cn } from '../lib/cn';

export const controlClass = (error?: string) =>
  cn(
    'focus-ring w-full rounded-md border bg-card px-3 text-body text-ink placeholder:text-ink-secondary disabled:cursor-not-allowed disabled:bg-canvas',
    error ? 'border-status-error' : 'border-border-input',
  );
