import { ChevronRight } from 'lucide-react';
import { Link, useLocation } from 'react-router-dom';
import { breadcrumbsFor } from './navigation';

export function Breadcrumbs() {
  const crumbs = breadcrumbsFor(useLocation().pathname);
  return (
    <nav aria-label="Breadcrumb" className="min-w-0">
      <ol className="flex items-center gap-1 text-meta text-ink-secondary">
        {crumbs.map((c, i) => {
          const last = i === crumbs.length - 1;
          return (
            <li key={`${c.label}-${i}`} className="flex min-w-0 items-center gap-1">
              {c.to && !last ? (
                <Link to={c.to} className="focus-ring rounded-sm hover:text-blue hover:underline">
                  {c.label}
                </Link>
              ) : (
                <span aria-current={last ? 'page' : undefined} className="truncate text-ink">
                  {c.label}
                </span>
              )}
              {!last && <ChevronRight aria-hidden="true" width={14} height={14} />}
            </li>
          );
        })}
      </ol>
    </nav>
  );
}
