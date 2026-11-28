import { ChevronLeft, ChevronRight } from 'lucide-react';
import { useEffect, useState, type ReactNode } from 'react';
import { cn } from '../lib/cn';

export interface Column<T> {
  key: string;
  header: string;
  render: (row: T) => ReactNode;
  className?: string;
  /** Keep the cell on one line (identifiers, dates, badges). Wide tables scroll horizontally. */
  nowrap?: boolean;
}

export const DEFAULT_PAGE_SIZE = 25;

/**
 * Bordered, accessible data table. Wide tables scroll inside their own container. Long lists are
 * paged on the client (`pageSize`, default 25; pass 0 to show every row).
 */
export function DataTable<T>({
  caption,
  columns,
  rows,
  rowKey,
  pageSize = DEFAULT_PAGE_SIZE,
}: {
  caption: string;
  columns: Column<T>[];
  rows: T[];
  rowKey: (row: T) => string;
  pageSize?: number;
}) {
  const [page, setPage] = useState(1);
  // A new result set (filter, search, refresh) starts again on the first page.
  useEffect(() => setPage(1), [rows]);

  const paged = pageSize > 0 && rows.length > pageSize;
  const pages = paged ? Math.ceil(rows.length / pageSize) : 1;
  const current = Math.min(page, pages);
  const start = paged ? (current - 1) * pageSize : 0;
  const visible = paged ? rows.slice(start, start + pageSize) : rows;

  return (
    <div className="overflow-hidden rounded-md border border-border bg-card">
      <div className="relative overflow-x-auto">
        <table className="w-full border-collapse text-left text-body">
          <caption className="sr-only">{caption}</caption>
          <thead className="bg-canvas">
            <tr>
              {columns.map((c) => (
                <th
                  key={c.key}
                  scope="col"
                  className="whitespace-nowrap border-b border-border px-3 py-3 text-meta uppercase tracking-wide text-ink-secondary"
                >
                  {c.header}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {visible.map((row) => (
              <tr key={rowKey(row)} className="border-b border-border last:border-b-0 hover:bg-canvas/60">
                {columns.map((c) => (
                  <td key={c.key} className={cn(c.className ?? 'px-3 py-3 align-middle', c.nowrap && 'whitespace-nowrap')}>
                    {c.render(row)}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {paged && (
        <nav
          aria-label={`${caption} pages`}
          className="flex flex-wrap items-center justify-between gap-3 border-t border-border px-3 py-3"
        >
          <p className="text-meta text-ink-secondary" aria-live="polite">
            Showing {start + 1}–{start + visible.length} of {rows.length}
          </p>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => setPage(current - 1)}
              disabled={current === 1}
              className="focus-ring inline-flex h-9 items-center gap-1 rounded-md border border-border-input bg-card px-3 text-button text-ink hover:bg-canvas disabled:cursor-not-allowed disabled:opacity-50"
            >
              <ChevronLeft aria-hidden="true" width={16} height={16} />
              Previous
            </button>
            <span className="text-meta text-ink-secondary">
              Page {current} of {pages}
            </span>
            <button
              type="button"
              onClick={() => setPage(current + 1)}
              disabled={current === pages}
              className="focus-ring inline-flex h-9 items-center gap-1 rounded-md border border-border-input bg-card px-3 text-button text-ink hover:bg-canvas disabled:cursor-not-allowed disabled:opacity-50"
            >
              Next
              <ChevronRight aria-hidden="true" width={16} height={16} />
            </button>
          </div>
        </nav>
      )}
    </div>
  );
}
