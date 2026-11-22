import { Check } from 'lucide-react';
import { useId, useRef, useState } from 'react';
import { Alert, Button, DEFAULT_DOCUMENT_RULE, formatBytes, validateFiles } from '../../design-system';
import { cn } from '../../lib/cn';

/** Shown wherever the candidate enters information or uploads documents. */
export function NoCredentialsNotice({ organization }: { organization: string }) {
  return (
    <Alert tone="warning" title="Never share passwords or OTPs">
      VerifyAI and {organization} will never ask for passwords, one-time passwords (OTPs), Aadhaar OTPs, bank PINs
      or login details for EPFO, UAN or any government portal. Do not enter them here or include them in
      documents.
    </Alert>
  );
}

export interface StepDef<T extends string> {
  id: T;
  label: string;
  done: boolean;
  available: boolean;
}

export function Stepper<T extends string>({
  steps,
  current,
  onSelect,
}: {
  steps: Array<StepDef<T>>;
  current: T;
  onSelect: (id: T) => void;
}) {
  return (
    <nav aria-label="Steps" className="mb-6">
      <ol className="flex flex-wrap gap-2">
        {steps.map((s, i) => {
          const isCurrent = s.id === current;
          return (
            <li key={s.id}>
              <button
                type="button"
                disabled={!s.available}
                aria-current={isCurrent ? 'step' : undefined}
                onClick={() => onSelect(s.id)}
                className={cn(
                  'focus-ring inline-flex items-center gap-2 rounded-md border px-3 py-1.5 text-meta',
                  isCurrent ? 'border-blue bg-blue text-white' : 'border-border-input bg-card text-ink',
                  !s.available && 'cursor-not-allowed text-ink-secondary',
                )}
              >
                {s.done ? (
                  <Check aria-hidden="true" width={14} height={14} />
                ) : (
                  <span aria-hidden="true">{i + 1}.</span>
                )}
                {s.label}
                {s.done && <span className="sr-only">(completed)</span>}
              </button>
            </li>
          );
        })}
      </ol>
    </nav>
  );
}

/**
 * A button that opens the file chooser and hands back one validated file. Client-side checks only
 * give quick feedback; the server re-validates every file.
 */
export function FilePickButton({
  label,
  maxBytes,
  onFile,
  loading,
  disabled,
  variant = 'secondary',
}: {
  label: string;
  maxBytes: number;
  onFile: (file: File) => void;
  loading?: boolean;
  disabled?: boolean;
  variant?: 'primary' | 'secondary';
}) {
  const ref = useRef<HTMLInputElement>(null);
  const id = useId();
  const [error, setError] = useState<string | null>(null);
  const rule = { ...DEFAULT_DOCUMENT_RULE, maxSizeBytes: maxBytes, maxFiles: 1 };
  return (
    <div className="flex flex-col gap-1">
      <input
        ref={ref}
        type="file"
        tabIndex={-1}
        aria-hidden="true"
        data-upload-for={label}
        className="sr-only"
        accept=".pdf,.png,.jpg,.jpeg,application/pdf,image/png,image/jpeg"
        disabled={disabled || loading}
        onChange={(e) => {
          const result = validateFiles(Array.from(e.target.files ?? []), rule);
          e.target.value = '';
          setError(result.rejected[0]?.reason ?? null);
          const file = result.accepted[0];
          if (file) onFile(file);
        }}
      />
      <Button
        variant={variant}
        loading={loading}
        disabled={disabled}
        aria-describedby={error ? `${id}-error` : undefined}
        onClick={() => ref.current?.click()}
      >
        {label}
      </Button>
      {error && (
        <p id={`${id}-error`} role="alert" className="text-meta text-status-error">
          {error}
        </p>
      )}
    </div>
  );
}

export const FILE_HINT = (maxBytes: number) => `PDF, PNG, JPG or JPEG, up to ${formatBytes(maxBytes)}.`;
