import { Checkbox } from '../../design-system';
import type { EvidenceArea, EvidenceOption, EvidenceType } from './api';
import { AREA_LABELS } from './presentation';

const AREAS: EvidenceArea[] = ['IDENTITY', 'EMPLOYMENT', 'EDUCATION', 'UAN'];

/** Required-evidence picker grouped by review area (one fieldset per area). */
export function EvidenceSelector({
  options,
  value,
  onChange,
  error,
}: {
  options: EvidenceOption[];
  value: EvidenceType[];
  onChange: (value: EvidenceType[]) => void;
  error?: string;
}) {
  const toggle = (t: EvidenceType, on: boolean) =>
    onChange(on ? [...value, t] : value.filter((v) => v !== t));
  return (
    <div className="flex flex-col gap-3" role="group" aria-labelledby="evidence-legend" aria-describedby={error ? 'evidence-error' : undefined}>
      <p id="evidence-legend" className="text-meta text-ink">
        Required evidence <span aria-hidden="true" className="text-status-error">*</span>
      </p>
      <div className="grid gap-4 sm:grid-cols-2">
        {AREAS.map((area) => {
          const items = options.filter((o) => o.area === area);
          if (items.length === 0) return null;
          return (
            <fieldset key={area} className="rounded-md border border-border p-3">
              <legend className="px-1 text-meta text-ink-secondary">{AREA_LABELS[area]}</legend>
              <div className="flex flex-col gap-2">
                {items.map((o) => (
                  <Checkbox
                    key={o.document_type}
                    label={o.label}
                    checked={value.includes(o.document_type)}
                    onChange={(e) => toggle(o.document_type, e.target.checked)}
                  />
                ))}
              </div>
            </fieldset>
          );
        })}
      </div>
      {error && (
        <p id="evidence-error" className="text-meta text-status-error">
          {error}
        </p>
      )}
      <p className="text-meta text-ink-secondary">
        UAN/EPFO evidence is reviewed only as candidate-provided documents. VerifyAI never asks for EPFO passwords or OTPs.
      </p>
    </div>
  );
}
