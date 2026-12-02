import { Link } from 'react-router-dom';
import { StatusBadge } from '../../design-system';
import { linkClass } from '../../lib/linkStyles';
import type { MatrixCell, MatrixColumn, MatrixRow, MatrixSection } from './api';
import { CELL_MATCH, MAPPING_LABELS, REVIEW_STATUS_NOTE, ROW_RESULT, confidenceText } from './presentation';

function CellContent({ cell }: { cell: MatrixCell }) {
  if (cell.match === 'NOT_APPLICABLE') {
    return (
      <span className="text-ink-secondary">
        <span aria-hidden="true">—</span>
        <span className="sr-only">Not part of this document</span>
      </span>
    );
  }
  const marker = CELL_MATCH[cell.match];
  return (
    <div className="flex flex-col items-start gap-1">
      {cell.value !== null ? (
        <span className="break-words text-ink">{cell.value}</span>
      ) : cell.column === 'candidate' ? (
        <span className="italic text-ink-secondary">Not declared</span>
      ) : null}
      {marker && !(cell.match === 'MISSING' && cell.column === 'candidate') && (
        <StatusBadge tone={marker.tone} label={marker.label} />
      )}
      {cell.match === 'NORMALIZED' && cell.mappings.length > 0 && (
        <span className="text-meta text-ink-secondary">
          After normalising: {cell.mappings.map((m) => MAPPING_LABELS[m] ?? m).join(', ')}
        </span>
      )}
      {cell.review_status && REVIEW_STATUS_NOTE[cell.review_status] && (
        <span className="text-meta text-ink-secondary">Value {REVIEW_STATUS_NOTE[cell.review_status]}</span>
      )}
      {cell.column !== 'candidate' && cell.value !== null && cell.confidence != null && cell.review_status !== 'EDITED' && (
        <span className="text-meta text-ink-secondary">Confidence: {confidenceText(cell)}</span>
      )}
    </div>
  );
}

/**
 * Side-by-side comparison of one subject (identity, an employment or a qualification): the
 * candidate's declared value and the reviewed value from each document, with a per-field result.
 */
export function EvidenceMatrix({
  caseId,
  section,
  onViewSource,
  linkDocuments = true,
}: {
  caseId: string;
  section: MatrixSection;
  /** When set, document cells get a "View source" button (opens a drawer instead of navigating). */
  onViewSource?: (cell: MatrixCell, row: MatrixRow, column: MatrixColumn) => void;
  /** Column headers link to the extraction review page (the stand-alone page keeps this). */
  linkDocuments?: boolean;
}) {
  const columns = new Map(section.columns.map((c) => [c.key, c]));
  return (
    // A horizontally scrollable region must be keyboard-focusable (WCAG 2.1.1, axe
    // scrollable-region-focusable); it is labelled so screen readers announce it.
    // eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex
    <div className="focus-ring overflow-x-auto rounded-lg border border-border" tabIndex={0} role="region" aria-label={`${section.title} comparison`}>
      <table className="w-full min-w-[640px] border-collapse text-left text-body">
        <caption className="sr-only">{section.title}: candidate-declared values compared with document values</caption>
        <thead className="bg-canvas">
          <tr>
            <th scope="col" className="px-3 py-2 text-meta font-semibold text-ink-secondary">
              Field
            </th>
            {section.columns.map((c) => (
              <th key={c.key} scope="col" className="px-3 py-2 text-meta font-semibold text-ink-secondary">
                {c.document_id && linkDocuments ? (
                  <Link to={`/cases/${caseId}/documents/${c.document_id}/review`} className={linkClass}>
                    {c.label}
                  </Link>
                ) : (
                  c.label
                )}
              </th>
            ))}
            <th scope="col" className="px-3 py-2 text-meta font-semibold text-ink-secondary">
              Result
            </th>
          </tr>
        </thead>
        <tbody>
          {section.rows.map((row) => {
            const result = ROW_RESULT[row.result];
            return (
              <tr key={row.key} className="border-t border-border align-top">
                <th scope="row" className="px-3 py-3 font-semibold text-ink">
                  {row.label}
                </th>
                {row.cells.map((cell) => {
                  const column = columns.get(cell.column);
                  const viewable = onViewSource && column && cell.document_id && cell.match !== 'NOT_APPLICABLE';
                  return (
                    <td key={cell.column} className="px-3 py-3">
                      <CellContent cell={cell} />
                      {viewable && (
                        <button
                          type="button"
                          onClick={() => onViewSource(cell, row, column)}
                          aria-label={`View source: ${row.label} in ${column.label}`}
                          className={`${linkClass} mt-1 text-meta`}
                        >
                          View source
                        </button>
                      )}
                    </td>
                  );
                })}
                <td className="px-3 py-3">
                  <StatusBadge tone={result.tone} label={result.label} />
                  {row.reason && <p className="mt-1 min-w-[12rem] text-meta text-ink-secondary">{row.reason}</p>}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
