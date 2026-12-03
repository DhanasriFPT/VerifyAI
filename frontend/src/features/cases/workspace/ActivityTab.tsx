import { ArrowDownUp } from 'lucide-react';
import { useState } from 'react';
import { Button, EmptyState, ErrorState, Timeline } from '../../../design-system';
import { problemMessage } from '../../../lib/problems';
import { AgentHistory } from '../../agents/AgentHistory';
import { hasPermission, useMe } from '../../auth/useAuth';
import { ROLE_LABELS, type RoleCode } from '../../auth/types';
import { useCaseActivity, type ActivityItem, type CaseDetail } from '../api';
import { toTimelineItem } from '../presentation';
import { Block, FilterBar, TabSkeleton } from './shared';

type ActorFilter = 'all' | 'hr' | 'candidate' | 'analyst' | 'ai' | 'system';

const FILTERS: Array<{ value: ActorFilter; label: string; test: (a: ActivityItem) => boolean }> = [
  { value: 'all', label: 'All', test: () => true },
  { value: 'hr', label: 'HR', test: (a) => a.actor_type === 'USER' && (a.actor_roles ?? []).includes('HR_RECRUITER') },
  { value: 'candidate', label: 'Candidate', test: (a) => a.actor_type === 'CANDIDATE' },
  { value: 'analyst', label: 'BGV Analyst', test: (a) => a.actor_type === 'USER' && (a.actor_roles ?? []).includes('BGV_ANALYST') },
  { value: 'ai', label: 'AI', test: (a) => a.actor_type === 'AI' },
  { value: 'system', label: 'System', test: (a) => a.actor_type === 'SYSTEM' },
];

function withRole(a: ActivityItem) {
  const item = toTimelineItem(a);
  const roles = (a.actor_roles ?? []).map((r) => ROLE_LABELS[r as RoleCode] ?? r);
  return roles.length && item.actorName ? { ...item, actorName: `${item.actorName} (${roles.join(', ')})` } : item;
}

/** Audit-style case timeline (loaded only when this tab is opened). */
export default function ActivityTab({ c }: { c: CaseDetail }) {
  const q = useCaseActivity(c.id);
  const { data: me } = useMe();
  const [filter, setFilter] = useState<ActorFilter>('all');
  const [newestFirst, setNewestFirst] = useState(false);

  if (q.isPending) return <TabSkeleton label="Loading activity" />;
  if (q.isError) return <ErrorState description={problemMessage(q.error)} onRetry={() => void q.refetch()} />;

  const test = FILTERS.find((f) => f.value === filter)?.test ?? (() => true);
  // The API returns newest first; the timeline reads chronologically unless reversed.
  const ordered = newestFirst ? q.data : [...q.data].reverse();
  const items = ordered.filter(test).map(withRole);

  const activity = (
    <Block
      title="Activity"
      description="Recorded in the tamper-evident audit log."
      actions={
        <Button variant="ghost" onClick={() => setNewestFirst((v) => !v)} aria-pressed={newestFirst}>
          <ArrowDownUp aria-hidden="true" width={16} height={16} />
          {newestFirst ? 'Newest first' : 'Oldest first'}
        </Button>
      }
    >
      <div className="mb-4">
        <FilterBar
          label="Filter activity by actor"
          value={filter}
          onChange={setFilter}
          options={FILTERS.map((f) => ({ value: f.value, label: f.label, count: q.data.filter(f.test).length }))}
        />
      </div>
      {items.length === 0 ? <EmptyState title="No activity for this filter" /> : <Timeline label="Case activity" items={items} />}
    </Block>
  );
  if (!hasPermission(me, 'discrepancies:read')) return activity;
  return (
    <div className="flex flex-col gap-4">
      {activity}
      <Block title="AI agent history" description="Every agent run, and what people decided about its findings. Records cannot be changed.">
        <AgentHistory caseId={c.id} />
      </Block>
    </div>
  );
}
