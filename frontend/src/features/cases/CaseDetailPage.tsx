import * as RadixTabs from '@radix-ui/react-tabs';
import { lazy, Suspense } from 'react';
import { useParams, useSearchParams } from 'react-router-dom';
import { Alert, ErrorState, LoadingState } from '../../design-system';
import { cn } from '../../lib/cn';
import { problemMessage } from '../../lib/problems';
import { hasPermission, useMe } from '../auth/useAuth';
import { usePreliminaryReview } from '../discrepancies/api';
import { useCase, useCaseDocuments, type CaseDetail } from './api';
import { CaseHeader } from './workspace/CaseHeader';
import { TabSkeleton } from './workspace/shared';
import { defaultTab, isWorkspaceTab, visibleTabs, type TabDef, type WorkspaceTab } from './workspace/tabs';

// Each tab is its own chunk and fetches its own data only when it is opened.
const ReportTab = lazy(() => import('./workspace/ReportTab'));
const EvidenceTab = lazy(() => import('./workspace/EvidenceTab'));
const DiscrepanciesTab = lazy(() => import('./workspace/DiscrepanciesTab'));
const DocumentsTab = lazy(() => import('./workspace/DocumentsTab'));
const AIReviewTab = lazy(() => import('./workspace/AIReviewTab'));
const ClarificationsTab = lazy(() => import('./workspace/ClarificationsTab'));
const ActivityTab = lazy(() => import('./workspace/ActivityTab'));
const DetailsTab = lazy(() => import('./workspace/DetailsTab'));

const PANELS: Record<WorkspaceTab, React.ComponentType<{ c: CaseDetail; go: (tab: WorkspaceTab) => void }>> = {
  report: ReportTab,
  evidence: EvidenceTab,
  discrepancies: DiscrepanciesTab,
  documents: DocumentsTab,
  'ai-review': AIReviewTab,
  clarifications: ClarificationsTab,
  activity: ActivityTab,
  details: DetailsTab,
};

interface Counter {
  value: number;
  /** Outstanding work is shown in amber; plain totals are neutral. */
  outstanding: boolean;
}

/** Tab counters from real data. Uses the same cached queries as the tabs (no extra requests). */
function useCounters(c: CaseDetail, tabs: readonly TabDef[]): Partial<Record<WorkspaceTab, Counter>> {
  const me = useMe().data;
  const has = (id: WorkspaceTab) => tabs.some((t) => t.id === id);
  const review = usePreliminaryReview(c.id, has('discrepancies') && c.submitted_at !== null);
  const documents = useCaseDocuments(c.id, has('documents') && c.consent !== null);
  const out: Partial<Record<WorkspaceTab, Counter>> = {};
  const run = review.data?.run;
  const workspace = review.data?.review;
  if (run) {
    const open = workspace ? workspace.open_count + workspace.follow_up_count : run.discrepancies.length;
    if (open > 0) out.discrepancies = { value: open, outstanding: true };
    const low = run.discrepancies.filter((d) => d.code === 'LOW_EXTRACTION_CONFIDENCE').length;
    if (low > 0 && hasPermission(me, 'reviews:read')) out['ai-review'] = { value: low, outstanding: true };
  }
  const pending = workspace?.clarifications.filter((x) => x.status === 'OPEN').length ?? 0;
  if (pending > 0) out.clarifications = { value: pending, outstanding: true };
  const docs = documents.data?.filter((d) => !d.removed_at).length ?? 0;
  if (docs > 0) out.documents = { value: docs, outstanding: false };
  return out;
}

function CounterBadge({ counter, label }: { counter: Counter; label: string }) {
  return (
    <span
      className={cn(
        'rounded-full px-2 py-0.5 text-meta',
        counter.outstanding ? 'bg-[#FEF3C7] text-[#92400E]' : 'border border-border bg-canvas text-ink-secondary',
      )}
    >
      {counter.value}
      <span className="sr-only"> {counter.outstanding ? `${label} needing attention` : label}</span>
    </span>
  );
}

/**
 * BGV case workspace: a sticky case header and one tab at a time. The active tab is kept in the
 * URL (?tab=...), so refresh, links and browser back/forward restore it.
 */
export function CaseDetailPage() {
  const { caseId } = useParams();
  const me = useMe().data;
  const detail = useCase(caseId);
  const [params, setParams] = useSearchParams();

  if (detail.isPending) return <LoadingState label="Loading case" />;
  if (detail.isError)
    return <ErrorState title="Case unavailable" description={problemMessage(detail.error)} onRetry={() => void detail.refetch()} />;
  return <Workspace c={detail.data} tabs={visibleTabs(me)} requested={params.get('tab')} setParams={setParams} />;
}

function Workspace({
  c,
  tabs,
  requested,
  setParams,
}: {
  c: CaseDetail;
  tabs: TabDef[];
  requested: string | null;
  setParams: ReturnType<typeof useSearchParams>[1];
}) {
  const counters = useCounters(c, tabs);
  const allowed = isWorkspaceTab(requested) && tabs.some((t) => t.id === requested);
  const active: WorkspaceTab = allowed ? (requested as WorkspaceTab) : defaultTab(c, tabs);
  const denied = requested !== null && !allowed;
  // Pushes a history entry, so the browser back button returns to the previous tab.
  const go = (tab: WorkspaceTab) => setParams((p) => {
    const next = new URLSearchParams(p);
    next.set('tab', tab);
    return next;
  });
  const Panel = PANELS[active];
  const activeLabel = tabs.find((t) => t.id === active)?.label ?? '';

  return (
    <RadixTabs.Root value={active} onValueChange={(v) => go(v as WorkspaceTab)} activationMode="manual">
      <div className="z-20 -mt-2 flex flex-col gap-3 bg-canvas pb-3 pt-2 md:sticky md:top-[57px]">
        <CaseHeader c={c} />

        {/* Phone: one compact selector instead of eight cramped tabs. */}
        <div className="md:hidden">
          <label htmlFor="case-section" className="mb-1 block text-meta text-ink">
            Case section
          </label>
          <select
            id="case-section"
            value={active}
            onChange={(e) => go(e.target.value as WorkspaceTab)}
            className="focus-ring h-11 w-full rounded-md border border-border-input bg-card px-3 text-button text-ink"
          >
            {tabs.map((t) => (
              <option key={t.id} value={t.id}>
                {t.label}
                {counters[t.id] ? ` (${counters[t.id]?.value})` : ''}
              </option>
            ))}
          </select>
        </div>

        {/* Desktop/tablet: one row of tabs; scrolls horizontally inside the bar if it overflows. */}
        <RadixTabs.List
          aria-label="Case sections"
          className="hidden overflow-x-auto overflow-y-hidden rounded-lg border border-border bg-card px-2 shadow-card [scrollbar-width:none] md:flex [&::-webkit-scrollbar]:hidden"
        >
          {tabs.map((t) => {
            const counter = counters[t.id];
            return (
              <RadixTabs.Trigger
                key={t.id}
                value={t.id}
                className={cn(
                  'focus-ring inline-flex shrink-0 items-center gap-2 whitespace-nowrap border-b-[3px] border-transparent px-3 py-3 text-button font-normal text-ink-secondary',
                  'hover:bg-[#F1F5F9]',
                  'data-[state=active]:border-teal data-[state=active]:font-semibold data-[state=active]:text-blue',
                )}
              >
                {t.label}
                {counter && <CounterBadge counter={counter} label={t.label} />}
              </RadixTabs.Trigger>
            );
          })}
        </RadixTabs.List>
      </div>

      {denied && (
        <Alert tone="warning" className="mb-4">
          The requested section is not available for your role. Showing {activeLabel} instead.
        </Alert>
      )}

      <RadixTabs.Content value={active} className="focus-ring rounded-lg pt-1" aria-label={activeLabel}>
        <Suspense fallback={<TabSkeleton />}>
          <Panel c={c} go={go} />
        </Suspense>
      </RadixTabs.Content>
    </RadixTabs.Root>
  );
}
