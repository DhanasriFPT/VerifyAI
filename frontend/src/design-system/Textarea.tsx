import { forwardRef, type TextareaHTMLAttributes } from 'react';
import { cn } from '../lib/cn';
import { Field, type FieldProps } from './Field';
import { controlClass } from './fieldStyles';

export type TextareaProps = FieldProps & Omit<TextareaHTMLAttributes<HTMLTextAreaElement>, 'className'>;

export const Textarea = forwardRef<HTMLTextAreaElement, TextareaProps>(function Textarea(
  { label, hint, error, required, className, id, rows = 4, ...rest },
  ref,
) {
  return (
    <Field label={label} hint={hint} error={error} required={required} className={className} id={id}>
      {(control) => (
        <textarea ref={ref} rows={rows} {...control} {...rest} className={cn(controlClass(error), 'py-2')} />
      )}
    </Field>
  );
});
