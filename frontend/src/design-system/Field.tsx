import { useId, type ReactNode } from 'react';
import { cn } from '../lib/cn';

export interface FieldProps {
  label: string;
  hint?: string;
  error?: string;
  required?: boolean;
  className?: string;
}

export interface FieldControlProps {
  id: string;
  'aria-invalid'?: true;
  'aria-describedby'?: string;
  required?: boolean;
}

/** Label + hint + error wrapper shared by Input, Select and Textarea (WCAG 1.3.1 / 3.3.1). */
export function Field({
  label,
  hint,
  error,
  required,
  className,
  id,
  children,
}: FieldProps & { id?: string; children: (control: FieldControlProps) => ReactNode }) {
  const autoId = useId();
  const controlId = id ?? autoId;
  const hintId = hint ? `${controlId}-hint` : undefined;
  const errorId = error ? `${controlId}-error` : undefined;
  return (
    <div className={cn('flex flex-col gap-1', className)}>
      <label htmlFor={controlId} className="text-meta text-ink">
        {label}
        {required && (
          <span aria-hidden="true" className="ml-0.5 text-status-error">
            *
          </span>
        )}
      </label>
      {children({
        id: controlId,
        required,
        'aria-invalid': error ? true : undefined,
        'aria-describedby': [hintId, errorId].filter(Boolean).join(' ') || undefined,
      })}
      {hint && (
        <p id={hintId} className="text-meta text-ink-secondary">
          {hint}
        </p>
      )}
      {error && (
        <p id={errorId} className="text-meta text-status-error">
          {error}
        </p>
      )}
    </div>
  );
}
