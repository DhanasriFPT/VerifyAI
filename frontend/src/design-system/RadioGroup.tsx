import { useId } from 'react';
import { cn } from '../lib/cn';

export interface RadioOption {
  value: string;
  label: string;
  description?: string;
  disabled?: boolean;
}

/** Native radios in a fieldset/legend group: arrow-key navigation comes from the browser. */
export function RadioGroup({
  legend,
  name,
  options,
  value,
  onChange,
  error,
  required,
  className,
}: {
  legend: string;
  name: string;
  options: RadioOption[];
  value: string | undefined;
  onChange: (value: string) => void;
  error?: string;
  required?: boolean;
  className?: string;
}) {
  const groupId = useId();
  const errorId = error ? `${groupId}-error` : undefined;
  return (
    <fieldset
      className={cn('flex flex-col gap-2', className)}
      aria-describedby={errorId}
      aria-invalid={error ? true : undefined}
    >
      <legend className="mb-1 text-meta text-ink">
        {legend}
        {required && (
          <span aria-hidden="true" className="ml-0.5 text-status-error">
            *
          </span>
        )}
      </legend>
      {options.map((o) => {
        const id = `${groupId}-${o.value}`;
        return (
          <div key={o.value} className="flex items-start gap-2">
            <input
              id={id}
              type="radio"
              name={name}
              value={o.value}
              checked={value === o.value}
              disabled={o.disabled}
              required={required}
              onChange={() => onChange(o.value)}
              aria-describedby={o.description ? `${id}-desc` : undefined}
              className="focus-ring mt-0.5 h-4 w-4 shrink-0 cursor-pointer accent-blue"
            />
            <div>
              <label htmlFor={id} className="cursor-pointer text-body text-ink">
                {o.label}
              </label>
              {o.description && (
                <p id={`${id}-desc`} className="text-meta text-ink-secondary">
                  {o.description}
                </p>
              )}
            </div>
          </div>
        );
      })}
      {error && (
        <p id={errorId} className="text-meta text-status-error">
          {error}
        </p>
      )}
    </fieldset>
  );
}
