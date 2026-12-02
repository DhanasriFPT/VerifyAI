import { FilterBar, StatusBadge, type StatusTone } from '../../design-system';
import type { MatrixCell, MatrixColumn, MatrixRow, MatrixSection } from './api';
import { MAPPING_LABELS, confidenceText } from './presentation';

/** Status of one check (one field in one document). Neutral words only - never a verdict. */
const CHECK_STATUS: Partial<Record<MatrixCell['match'], { label: string; tone: StatusTone }>> = {
  EXACT: { label: 'Match', tone: 'ok' },
  NORMALIZED: { label: 'Match after normalising', tone: 'ok' },
  MISMATCH: { label: 'Discrepancy', tone: 'review' },
  MISSING: { label: 'Not found in document', tone: 'incomplete' },
};

interface Check {
  key: string;
  row: MatrixRow;
  declared: MatrixCell | undefined;
  cell: MatrixCell | null;
  column: MatrixColumn | null;
}

function checksOf(section: MatrixSection): Check[] {
  const columns = new Map(section.columns.map((c) => [c.key, c]));
  const out: Check[] = [];
  for (const row of section.rows) {
    const declared = row.cells.find((c) => c.column === 'candidate');
    const docs = row.cells.filter((c) => c.column !== 'candidate' && c.match !== 'NOT_APPLICABLE');
    if (docs.length === 0) {
      out.push({ key: `${row.key}:none`, row, declared, cell: null, column: null });
      continue;
    }
    for (const cell of docs) out.push({ key: `${row.key}:${cell.column}`, row, declared, cell, column: columns.get(cell.column) ?? null });
  }
  return out;
}

function reasonFor({ row, declared, cell }: Check): string {
  if (!cell) return row.reason || 'There was no document value to compare.';
  const reference = declared?.match === 'BASELINE' ? "the candidate's declared value" : 'the other documents';
  switch (cell.match) {
    case 'EXACT':
      return `Same as ${reference}.`;
    case 'NORMALIZED':
      return `Same as ${reference} after normalising${cell.mappings.length ? `: ${cell.mappings.map((m) => MAPPING_LABELS[m] ?? m).join(', ')}` : ''}.`;
    case 'MISMATCH':
      return row.reason || `Differs from ${reference}. Human review is required.`;
    case 'MISSING':
      return row.reason && row.result === 'INCOMPLETE' ? row.reason : 'This value was not found in the document.';
    default:
      return row.reason ?? '';
  }
}

/**
 * The evidence matrix as a list of checks (one line per field and document): Check, Candidate
 * value, Document value, Source, Confidence, Status, Reason. Same data as the table by source.
 */
export function EvidenceChecks({ section }: { section: MatrixSection }) {
  const checks = checksOf(section);
  return (
    // eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex
    <div className="focus-ring overflow-x-auto rounded-lg border border-border" tabIndex={0} role="region" aria-label={`${section.title} checks`}>
      <table className="w-full min-w-[860px] border-collapse text-left text-body">
        <caption className="sr-only">{section.title}: one line per check</caption>
        <thead className="bg-canvas">
          <tr>
            {['Check', 'Candidate value', 'Document value', 'Source', 'Confidence', 'Status', 'Reason'].map((h) => (
              <th key={h} scope="col" className="px-3 py-2 text-meta font-semibold text-ink-secondary">
                {h}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {checks.map((ch) => {
            const status = ch.cell ? CHECK_STATUS[ch.cell.match] : undefined;
            return (
              <tr key={ch.key} className="border-t border-border align-top">
                <th scope="row" className="px-3 py-3 font-semibold text-ink">
                  {ch.row.label}
                </th>
                <td className="px-3 py-3 break-words">
                  {ch.declared?.value ?? <span className="italic text-ink-secondary">Not declared</span>}
                </td>
                <td className="px-3 py-3 break-words">{ch.cell?.value ?? <span className="text-ink-secondary">—</span>}</td>
                <td className="px-3 py-3">{ch.column?.label ?? <span className="text-ink-secondary">No document</span>}</td>
                <td className="whitespace-nowrap px-3 py-3">{ch.cell ? confidenceText(ch.cell) : '—'}</td>
                <td className="px-3 py-3">{status ? <StatusBadge tone={status.tone} label={status.label} /> : <StatusBadge tone="neutral" label="Not compared" />}</td>
                <td className="min-w-[16rem] px-3 py-3 text-meta text-ink-secondary">{reasonFor(ch)}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

export type EvidenceView = 'table' | 'checks';

/** Switch between the table by source and the list of checks. */
export function EvidenceViewToggle({ value, onChange }: { value: EvidenceView; onChange: (v: EvidenceView) => void }) {
  return (
    <FilterBar
      label="Evidence view"
      value={value}
      onChange={onChange}
      options={[
        { value: 'table', label: 'Table by source' },
        { value: 'checks', label: 'List of checks' },
      ]}
    />
  );
}
