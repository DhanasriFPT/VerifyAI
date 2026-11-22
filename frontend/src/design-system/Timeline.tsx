import { Cog, Sparkles, User, UserRound, type LucideIcon } from 'lucide-react';
import type { ReactNode } from 'react';
import { cn } from '../lib/cn';
import { formatDateTime } from '../lib/format';
import { Badge } from './Badge';

export type TimelineActor = 'USER' | 'CANDIDATE' | 'SYSTEM' | 'AI';

export interface TimelineItem {
  id: string;
  title: string;
  timestamp: string;
  actorType: TimelineActor;
  actorName?: string;
  description?: ReactNode;
}

const ACTORS: Record<TimelineActor, { icon: LucideIcon; label: string; className: string }> = {
  USER: { icon: User, label: 'Staff', className: 'bg-canvas text-navy' },
  CANDIDATE: { icon: UserRound, label: 'Candidate', className: 'bg-status-incomplete-bg text-status-incomplete' },
  SYSTEM: { icon: Cog, label: 'System', className: 'bg-canvas text-ink-secondary' },
  AI: { icon: Sparkles, label: 'AI', className: 'bg-ai-bg text-ai' },
};

/** Chronological activity list. AI events are always labelled as AI. */
export function Timeline({ items, label }: { items: TimelineItem[]; label: string }) {
  return (
    <ol aria-label={label} className="flex flex-col">
      {items.map((item, i) => {
        const actor = ACTORS[item.actorType];
        const Icon = actor.icon;
        const last = i === items.length - 1;
        return (
          <li key={item.id} className="relative flex gap-3 pb-6 last:pb-0">
            {!last && <span aria-hidden="true" className="absolute left-4 top-9 h-[calc(100%-2.25rem)] w-px bg-border" />}
            <span className={cn('flex h-8 w-8 shrink-0 items-center justify-center rounded-full', actor.className)}>
              <Icon aria-hidden="true" width={16} height={16} />
            </span>
            <div className="min-w-0 flex-1">
              <div className="flex flex-wrap items-center gap-2">
                <p className="text-button text-ink">{item.title}</p>
                {item.actorType === 'AI' && <Badge variant="ai">AI</Badge>}
              </div>
              <p className="text-meta text-ink-secondary">
                {actor.label}
                {item.actorName ? `: ${item.actorName}` : ''} ·{' '}
                <time dateTime={item.timestamp}>{formatDateTime(item.timestamp, '')}</time>
              </p>
              {item.description && <div className="mt-1 text-body text-ink">{item.description}</div>}
            </div>
          </li>
        );
      })}
    </ol>
  );
}
