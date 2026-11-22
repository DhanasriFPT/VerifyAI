import { forwardRef, useId, type InputHTMLAttributes } from 'react';
import { cn } from '../lib/cn';

export interface CheckboxProps extends Omit<InputHTMLAttributes<HTMLInputElement>, 'type'> {
  label: string;
  description?: string;
  error?: string;
}

export const Checkbox = forwardRef<HTMLInputElement, CheckboxProps>(function Checkbox(
  { label, description, error, id, className, ...rest },
  ref,
) {
  const autoId = useId();
  const inputId = id ?? autoId;
  const descId = description ? `${inputId}-desc` : undefined;
  const errorId = error ? `${inputId}-error` : undefined;
  return (
    <div className={cn('flex flex-col gap-1', className)}>
      <div className="flex items-start gap-2">
        <input
          ref={ref}
          id={inputId}
          type="checkbox"
          aria-invalid={error ? true : undefined}
          aria-describedby={[descId, errorId].filter(Boolean).join(' ') || undefined}
          className="focus-ring mt-0.5 h-4 w-4 shrink-0 cursor-pointer rounded border-border-input accent-blue"
          {...rest}
        />
        <div>
          <label htmlFor={inputId} className="cursor-pointer text-body text-ink">
            {label}
          </label>
          {description && (
            <p id={descId} className="text-meta text-ink-secondary">
              {description}
            </p>
          )}
        </div>
      </div>
      {error && (
        <p id={errorId} className="ml-6 text-meta text-status-error">
          {error}
        </p>
      )}
    </div>
  );
});
