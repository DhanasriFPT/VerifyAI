import { Eye, EyeOff } from 'lucide-react';
import { forwardRef, useState } from 'react';
import { cn } from '../lib/cn';
import { Field } from './Field';
import { controlClass } from './fieldStyles';
import type { InputProps } from './Input';

/** Password field, hidden by default, with an eye button that shows or hides what was typed. */
export const PasswordInput = forwardRef<HTMLInputElement, Omit<InputProps, 'type'>>(function PasswordInput(
  { label, hint, error, required, className, id, disabled, ...rest },
  ref,
) {
  const [visible, setVisible] = useState(false);
  const Icon = visible ? EyeOff : Eye;
  return (
    <Field label={label} hint={hint} error={error} required={required} className={className} id={id}>
      {(control) => (
        <div className="relative">
          <input
            ref={ref}
            autoCapitalize="none"
            autoCorrect="off"
            spellCheck={false}
            {...control}
            {...rest}
            disabled={disabled}
            type={visible ? 'text' : 'password'}
            // Microsoft Edge adds its own eye icon; hide it so there is only one.
            className={cn(controlClass(error), 'h-10 pr-11 [&::-ms-reveal]:hidden')}
          />
          <button
            type="button"
            disabled={disabled}
            onClick={() => setVisible((v) => !v)}
            aria-label={`${visible ? 'Hide' : 'Show'} ${label.toLowerCase()}`}
            aria-controls={control.id}
            className="focus-ring absolute inset-y-0 right-0 flex w-10 items-center justify-center rounded-md text-ink-secondary hover:text-ink disabled:cursor-not-allowed"
          >
            <Icon aria-hidden="true" width={18} height={18} />
          </button>
        </div>
      )}
    </Field>
  );
});
