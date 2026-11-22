import { FileText, UploadCloud, X } from 'lucide-react';
import { useId, useRef, useState, type DragEvent } from 'react';
import { cn } from '../lib/cn';
import { Button } from './Button';
import { DEFAULT_DOCUMENT_RULE, formatBytes, validateFiles, type FileRule, type RejectedFile } from './fileRules';

export function FileUploader({
  label,
  hint,
  rule = DEFAULT_DOCUMENT_RULE,
  files,
  onFilesChange,
  disabled = false,
}: {
  label: string;
  hint?: string;
  rule?: FileRule;
  files: File[];
  onFilesChange: (files: File[]) => void;
  disabled?: boolean;
}) {
  const inputRef = useRef<HTMLInputElement>(null);
  const id = useId();
  const [dragging, setDragging] = useState(false);
  const [rejected, setRejected] = useState<RejectedFile[]>([]);
  const allowedLabel = Object.values(rule.accept)
    .flat()
    .map((e) => e.replace('.', '').toUpperCase())
    .join(', ');

  const add = (incoming: File[]) => {
    const result = validateFiles(incoming, rule, files.length);
    setRejected(result.rejected);
    if (result.accepted.length) onFilesChange([...files, ...result.accepted]);
  };

  const onDrop = (e: DragEvent<HTMLDivElement>) => {
    e.preventDefault();
    setDragging(false);
    if (!disabled) add(Array.from(e.dataTransfer.files));
  };

  return (
    <div className="flex flex-col gap-3">
      <div
        onDragOver={(e) => {
          e.preventDefault();
          if (!disabled) setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={onDrop}
        className={cn(
          'flex flex-col items-center gap-2 rounded-lg border-2 border-dashed px-4 py-8 text-center transition-colors',
          dragging ? 'border-blue bg-status-incomplete-bg' : 'border-border-input bg-canvas',
          disabled && 'opacity-60',
        )}
      >
        <UploadCloud aria-hidden="true" width={32} height={32} className="text-blue" />
        <p id={`${id}-label`} className="text-card-title text-ink">
          {label}
        </p>
        <p id={`${id}-hint`} className="text-meta text-ink-secondary">
          {hint ?? `Drag and drop, or choose files. ${allowedLabel} up to ${formatBytes(rule.maxSizeBytes)} each.`}
        </p>
        {/* The visible button is the keyboard/screen-reader control; the native input stays hidden. */}
        <input
          ref={inputRef}
          type="file"
          tabIndex={-1}
          aria-hidden="true"
          multiple={rule.maxFiles !== 1}
          accept={Object.entries(rule.accept)
            .flatMap(([mime, exts]) => [mime, ...exts])
            .join(',')}
          disabled={disabled}
          className="sr-only"
          onChange={(e) => {
            add(Array.from(e.target.files ?? []));
            e.target.value = '';
          }}
        />
        <Button
          variant="secondary"
          disabled={disabled}
          onClick={() => inputRef.current?.click()}
          aria-describedby={`${id}-label ${id}-hint`}
        >
          Choose files
        </Button>
      </div>

      {rejected.length > 0 && (
        <ul role="alert" className="flex flex-col gap-1 rounded-md border border-status-error/30 bg-status-error-bg p-3">
          {rejected.map((r) => (
            <li key={r.name} className="text-meta text-status-error">
              <span className="font-semibold">{r.name}:</span> {r.reason}
            </li>
          ))}
        </ul>
      )}

      {files.length > 0 && (
        <ul aria-label="Selected files" className="flex flex-col divide-y divide-border rounded-md border border-border">
          {files.map((f, i) => (
            <li key={`${f.name}-${i}`} className="flex items-center gap-3 px-3 py-2">
              <FileText aria-hidden="true" width={18} height={18} className="shrink-0 text-ink-secondary" />
              <span className="min-w-0 flex-1 truncate text-body text-ink">{f.name}</span>
              <span className="text-meta text-ink-secondary">{formatBytes(f.size)}</span>
              <button
                type="button"
                aria-label={`Remove ${f.name}`}
                disabled={disabled}
                onClick={() => onFilesChange(files.filter((_, j) => j !== i))}
                className="focus-ring rounded-md p-1 text-ink-secondary hover:bg-canvas hover:text-ink"
              >
                <X aria-hidden="true" width={16} height={16} />
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
