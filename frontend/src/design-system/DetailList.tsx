import type { ReactNode } from 'react';

/** Label/value pairs as an accessible definition list (stacks on narrow screens). */
export function DetailList({ items }: { items: Array<[string, ReactNode]> }) {
  return (
    <dl className="grid grid-cols-1 gap-x-6 gap-y-3 sm:grid-cols-[minmax(8rem,auto),1fr]">
      {items.map(([term, value]) => (
        <div key={term} className="contents">
          <dt className="text-meta text-ink-secondary">{term}</dt>
          <dd className="break-words text-body text-ink">{value ?? '-'}</dd>
        </div>
      ))}
    </dl>
  );
}
