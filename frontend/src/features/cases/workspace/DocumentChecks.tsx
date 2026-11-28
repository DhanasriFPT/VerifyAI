import { AlertTriangle, CheckCircle2, Circle, Loader2, Lock, MinusCircle, XCircle, type LucideIcon } from 'lucide-react';
import { cn } from '../../../lib/cn';
import type { Stage, StageState } from './documentStages';

const STATE: Record<StageState, { label: string; icon: LucideIcon; className: string }> = {
  done: { label: 'Done', icon: CheckCircle2, className: 'text-status-ok' },
  running: { label: 'In progress', icon: Loader2, className: 'animate-spin text-ai' },
  waiting: { label: 'Waiting', icon: Circle, className: 'text-ink-secondary' },
  attention: { label: 'Needs attention', icon: AlertTriangle, className: 'text-status-review' },
  failed: { label: 'Could not complete', icon: XCircle, className: 'text-status-error' },
  limited: { label: 'Limited check', icon: AlertTriangle, className: 'text-status-review' },
  'not-performed': { label: 'Not performed', icon: MinusCircle, className: 'text-ink-secondary' },
  restricted: { label: 'Analysts only', icon: Lock, className: 'text-ink-secondary' },
};

/** Compact summary line plus an expandable list of every stage. */
export function DocumentChecks({ stages, label }: { stages: Stage[]; label: string }) {
  const count = (st: StageState) => stages.filter((s) => s.state === st).length;
  const parts = [
    `${count('done')} done`,
    count('running') ? `${count('running')} in progress` : null,
    count('attention') + count('limited') + count('failed') ? `${count('attention') + count('limited') + count('failed')} need attention` : null,
    count('not-performed') ? `${count('not-performed')} not performed` : null,
  ].filter(Boolean);
  return (
    <details className="group border-t border-border px-4 py-2">
      <summary className="focus-ring flex cursor-pointer list-none flex-wrap items-center justify-between gap-2 rounded-sm py-1 text-meta">
        <span className="flex items-center gap-2">
          <span aria-hidden="true" className="flex gap-0.5">
            {stages.map((s) => (
              <span
                key={s.label}
                className={cn(
                  'h-1.5 w-3 rounded-full',
                  s.state === 'done' ? 'bg-status-ok' : s.state === 'running' ? 'bg-ai' : ['attention', 'limited', 'failed'].includes(s.state) ? 'bg-status-review' : 'bg-border',
                )}
              />
            ))}
          </span>
          <span className="font-semibold text-ink">Processing checks:</span>
          <span className="text-ink-secondary">{parts.join(' · ')}</span>
        </span>
        <span className="font-semibold text-blue group-open:hidden">Show checks</span>
        <span className="hidden font-semibold text-blue group-open:inline">Hide checks</span>
      </summary>
      <ol aria-label={`Processing checks for ${label}`} className="mt-2 flex flex-col gap-2 pb-2">
        {stages.map((s, i) => {
          const { icon: Icon, label: stateLabel, className } = STATE[s.state];
          return (
            <li key={s.label} className="flex gap-3">
              <Icon aria-hidden="true" width={16} height={16} className={cn('mt-0.5 shrink-0', className)} />
              <div className="min-w-0 text-body">
                <p className="text-ink">
                  <span className="text-ink-secondary">{i + 1}.</span> <span className="font-semibold">{s.label}</span>
                  <span className="text-meta text-ink-secondary"> · {stateLabel}</span>
                </p>
                <p className="break-words text-meta text-ink-secondary">{s.detail}</p>
              </div>
            </li>
          );
        })}
      </ol>
    </details>
  );
}
