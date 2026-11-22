import { forwardRef, type InputHTMLAttributes } from 'react';
import { cn } from '../lib/cn';
import { Field, type FieldProps } from './Field';
import { controlClass } from './fieldStyles';

export type InputProps = FieldProps & Omit<InputHTMLAttributes<HTMLInputElement>, 'className'>;

export const Input = forwardRef<HTMLInputElement, InputProps>(function Input(
  { label, hint, error, required, className, id, ...rest },
  ref,
) {
  return (
    <Field label={label} hint={hint} error={error} required={required} className={className} id={id}>
      {(control) => <input ref={ref} {...control} {...rest} className={cn(controlClass(error), 'h-10')} />}
    </Field>
  );
});
