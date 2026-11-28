import { ArrowRight } from 'lucide-react';
import type { ReactNode } from 'react';
import { Link } from 'react-router-dom';
import { Card, EmptyState, ErrorState, OutcomeBadge, Skeleton, StatusBadge, type StatusTone } from '../../design-system';
import { duration, formatDate, timeAgo } from '../../lib/format';
import { linkClass } from '../../lib/linkStyles';
import { hasPermission, useMe } from '../auth/useAuth';
import { CaseStatusBadge } from '../cases/CaseStatusBadge';
import { CODE_LABELS } from '../discrepancies/presentation';
import { useReports } from '../reports/api';
import { useDashboardOverview, type AttentionReason, type DashboardOverview } from './api';

function ViewAll({ to, children }: { to: string; children: ReactNode }) {
  return (
    <Link to={to} className={`${linkClass} inline-flex items-center gap-1 text-meta`}>
      {children}
      <ArrowRight aria-hidden="true" width={14} height={14} />
    </Link>
  );
}

function PanelBody<T>({
  q,
  label,
  children,
}: {
  q: { isPending: boolean; isError: boolean; refetch: () => unknown; data?: T };
  label: string;
  children: (data: T) => ReactNode;
}) {
  if (q.isPending) return <Skeleton lines={4} label={`Loading ${label}`} />;
  if (q.isError || q.data === undefined) return <ErrorState onRetry={() => void q.refetch()} />;
  return <>{children(q.data)}</>;
}

// --- cases requiring attention ---------------------------------------------------------------

const REASONS: Record<AttentionReason, { label: string; tone: StatusTone }> = {
  REVIEW_REQUIRED: { label: 'Findings to review', tone: 'review' },
  INCOMPLETE: { label: 'Information missing', tone: 'incomplete' },
  CLARIFICATION_PENDING: { label: 'Awaiting clarification', tone: 'neutral' },
  EXTRACTION_REVIEW: { label: 'Values to confirm', tone: 'ai' },
  OVERDUE: { label: 'Past due date', tone: 'error' },
};

export function AttentionPanel({ q, viewAllTo }: { q: ReturnType<typeof useDashboardOverview>; viewAllTo: string }) {
  return (
    <Card
      title="Cases requiring attention"
      description="Open cases a person needs to act on, oldest first."
      actions={<ViewAll to={viewAllTo}>View all</ViewAll>}
    >
      <PanelBody q={q} label="cases requiring attention">
        {(data: DashboardOverview) =>
          !data.attention_cases?.length ? (
            <EmptyState title="Nothing needs attention" description="No open case is waiting for a review decision." />
          ) : (
            <ul aria-label="Cases requiring attention" className="flex flex-col divide-y divide-border">
              {data.attention_cases.map((c) => (
                <li key={c.case_id} className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1 py-2.5">
                  <div className="min-w-0">
                    <Link to={`/cases/${c.case_id}`} className={linkClass}>
                      {c.candidate_name}
                    </Link>
                    <p className="text-meta text-ink-secondary">
                      {c.case_reference} · {c.assigned_analyst_name ?? 'Unassigned'} · in this status{' '}
                      {timeAgo(c.status_changed_at).replace(' ago', '')}
                    </p>
                  </div>
                  <StatusBadge tone={REASONS[c.reason].tone} label={REASONS[c.reason].label} />
                </li>
              ))}
            </ul>
          )
        }
      </PanelBody>
    </Card>
  );
}

// --- recently updated -------------------------------------------------------------------------

export function RecentCasesPanel({ q }: { q: ReturnType<typeof useDashboardOverview> }) {
  return (
    <Card title="Recently updated cases" actions={<ViewAll to="/cases">All cases</ViewAll>}>
      <PanelBody q={q} label="recent cases">
        {(data: DashboardOverview) =>
          !data.recent_cases?.length ? (
            <EmptyState title="No cases yet" />
          ) : (
            <ul aria-label="Recent cases" className="flex flex-col divide-y divide-border">
              {data.recent_cases.slice(0, 6).map((r) => (
                <li key={r.case_id} className="flex flex-wrap items-center justify-between gap-2 py-2.5">
                  <div className="min-w-0">
                    <Link to={`/cases/${r.case_id}`} className={linkClass}>
                      {r.candidate_name}
                    </Link>
                    <p className="text-meta text-ink-secondary">
                      {r.case_reference} · updated {timeAgo(r.status_changed_at)}
                    </p>
                  </div>
                  <div className="flex flex-wrap gap-1.5">
                    <CaseStatusBadge status={r.status} />
                    <OutcomeBadge outcome={r.preliminary_outcome} />
                  </div>
                </li>
              ))}
            </ul>
          )
        }
      </PanelBody>
    </Card>
  );
}

// --- recent reports ---------------------------------------------------------------------------

export function RecentReportsPanel() {
  const reports = useReports({});
  return (
    <Card title="Recent reports" actions={<ViewAll to="/reports">All reports</ViewAll>}>
      <PanelBody q={reports} label="recent reports">
        {(data) =>
          data.items.length === 0 ? (
            <EmptyState title="No reports yet" description="Reports appear once an analyst generates them." />
          ) : (
            <ul aria-label="Recent reports" className="flex flex-col divide-y divide-border">
              {data.items.slice(0, 6).map((r) => (
                <li key={r.report_id} className="flex flex-wrap items-center justify-between gap-2 py-2.5">
                  <div className="min-w-0">
                    <Link to={`/cases/${r.case_id}/report`} className={linkClass}>
                      {r.candidate_name}
                    </Link>
                    <p className="text-meta text-ink-secondary">
                      {r.case_reference} · {r.report_status === 'APPROVED' ? 'approved' : 'draft'} · {formatDate(r.last_updated_at)}
                    </p>
                  </div>
                  <OutcomeBadge outcome={r.outcome} />
                </li>
              ))}
            </ul>
          )
        }
      </PanelBody>
    </Card>
  );
}

// --- document analysis summary ----------------------------------------------------------------

const QUALITY: Array<{ key: string; label: string; bar: string; tone: StatusTone }> = [
  { key: 'READABLE', label: 'Readable', bar: 'bg-status-ok', tone: 'ok' },
  { key: 'LOW_QUALITY', label: 'Low quality', bar: 'bg-status-review', tone: 'review' },
  { key: 'INCOMPLETE', label: 'Pages missing', bar: 'bg-status-incomplete', tone: 'incomplete' },
  { key: 'UNREADABLE', label: 'Unreadable', bar: 'bg-status-error', tone: 'error' },
  { key: 'NOT_ANALYSED', label: 'Not read yet', bar: 'bg-border-input', tone: 'neutral' },
];

export function DocumentAnalysisPanel({ q }: { q: ReturnType<typeof useDashboardOverview> }) {
  return (
    <Card title="Document analysis" description="Automated reading of current documents in open cases.">
      <PanelBody q={q} label="document analysis">
        {(data: DashboardOverview) => {
          const dq = data.document_quality;
          const ps = data.processing_status;
          if (!dq || !ps) return null;
          const total = QUALITY.reduce((s, x) => s + (dq.counts[x.key] ?? 0), 0);
          return (
            <div className="flex flex-col gap-4">
              {total > 0 && (
                <div aria-hidden="true" className="flex h-2.5 w-full gap-0.5 overflow-hidden rounded-full">
                  {QUALITY.map((x) => {
                    const n = dq.counts[x.key] ?? 0;
                    return n ? <span key={x.key} className={x.bar} style={{ width: `${(n / total) * 100}%` }} title={`${x.label}: ${n}`} /> : null;
                  })}
                </div>
              )}
              <ul aria-label="Documents by reading quality" className="grid grid-cols-2 gap-x-4 gap-y-1.5">
                {QUALITY.map((x) => (
                  <li key={x.key} className="flex items-center justify-between gap-2 text-body">
                    <span className="flex items-center gap-2 text-ink-secondary">
                      <span aria-hidden="true" className={`h-2.5 w-2.5 rounded-sm ${x.bar}`} />
                      {x.label}
                    </span>
                    <span className="font-semibold text-ink">{dq.counts[x.key] ?? 0}</span>
                  </li>
                ))}
              </ul>
              <dl className="grid grid-cols-2 gap-3 border-t border-border pt-3">
                <div>
                  <dt className="text-meta text-ink-secondary">Waiting to be read</dt>
                  <dd className="text-body font-semibold text-ink">{ps.documents_awaiting_analysis}</dd>
                </div>
                <div>
                  <dt className="text-meta text-ink-secondary">Oldest in queue</dt>
                  <dd className="text-body font-semibold text-ink">
                    {ps.oldest_queued_minutes == null ? '-' : duration(ps.oldest_queued_minutes)}
                  </dd>
                </div>
                <div>
                  <dt className="text-meta text-ink-secondary">Read in the last 7 days</dt>
                  <dd className="text-body font-semibold text-ink">{ps.analyses_last_7_days_completed}</dd>
                </div>
                <div>
                  <dt className="text-meta text-ink-secondary">Failed (7 days)</dt>
                  <dd className="text-body font-semibold text-ink">{ps.analyses_last_7_days_failed}</dd>
                </div>
              </dl>
              {dq.issues.length > 0 && (
                <div className="border-t border-border pt-3">
                  <p className="mb-1 text-meta text-ink-secondary">Needs a clearer copy or a look</p>
                  <ul aria-label="Documents with quality issues" className="flex flex-col gap-1">
                    {dq.issues.slice(0, 4).map((i) => (
                      <li key={i.document_id} className="text-body">
                        <Link to={`/cases/${i.case_id}/documents/${i.document_id}/review`} className={linkClass}>
                          {i.case_reference} · {i.document_label}
                        </Link>{' '}
                        <span className="text-meta text-ink-secondary">({QUALITY.find((x) => x.key === i.quality)?.label})</span>
                      </li>
                    ))}
                  </ul>
                </div>
              )}
            </div>
          );
        }}
      </PanelBody>
    </Card>
  );
}

// --- open findings ----------------------------------------------------------------------------

export function OpenFindingsPanel({ q }: { q: ReturnType<typeof useDashboardOverview> }) {
  return (
    <Card title="Open findings" description="Differences found by the comparison rules, not yet decided by a person.">
      <PanelBody q={q} label="open findings">
        {(data: DashboardOverview) => {
          const od = data.open_discrepancies;
          if (!od) return null;
          const rows = Object.entries(od.by_code).sort((a, b) => b[1] - a[1]).slice(0, 6);
          const max = Math.max(1, ...rows.map((r) => r[1]));
          return od.total === 0 ? (
            <EmptyState title="No open findings" />
          ) : (
            <div className="flex flex-col gap-3">
              <p className="text-body text-ink">
                <span className="text-[24px] font-bold leading-8">{od.total}</span> open in {od.cases} case{od.cases === 1 ? '' : 's'}
              </p>
              <ul aria-label="Open findings by type" className="flex flex-col gap-2">
                {rows.map(([code, n]) => (
                  <li key={code} title={`${CODE_LABELS[code] ?? code}: ${n}`}>
                    <div className="flex items-center justify-between gap-2 text-body">
                      <span className="truncate text-ink">{CODE_LABELS[code] ?? code}</span>
                      <span className="font-semibold text-ink">{n}</span>
                    </div>
                    <div aria-hidden="true" className="mt-1 h-1.5 w-full rounded-full bg-canvas">
                      <div className="h-1.5 rounded-r-[4px] bg-navy" style={{ width: `${(n / max) * 100}%` }} />
                    </div>
                  </li>
                ))}
              </ul>
            </div>
          );
        }}
      </PanelBody>
    </Card>
  );
}

// --- reviewer activity ------------------------------------------------------------------------

/** Wording for one action, or for several in a row ("reviewed 8 extracted values"). */
const ACTIVITY: Record<string, [string, (n: number) => string]> = {
  'field.reviewed': ['reviewed an extracted value', (n) => `reviewed ${n} extracted values`],
  'extraction_review.completed': ['completed extraction review', (n) => `completed extraction review ${n} times`],
  'discrepancy.resolved': ['recorded a decision on a finding', (n) => `recorded decisions on ${n} findings`],
  'clarification.requested': ['requested a clarification', (n) => `requested ${n} clarifications`],
  'report.generated': ['generated a report', (n) => `generated ${n} report versions`],
  'report.approved': ['approved a report', (n) => `approved ${n} reports`],
};

type ActivityItem = NonNullable<DashboardOverview['reviewer_activity']>[number];

/** Consecutive identical actions (same person, action and case) become one line. */
function groupActivity(items: ActivityItem[]): Array<ActivityItem & { count: number }> {
  const groups: Array<ActivityItem & { count: number }> = [];
  for (const a of items) {
    const last = groups.at(-1);
    if (last && last.action === a.action && last.actor_name === a.actor_name && last.case_id === a.case_id) last.count += 1;
    else groups.push({ ...a, count: 1 });
  }
  return groups.slice(0, 6);
}

function activityText(action: string, count: number): string {
  const w = ACTIVITY[action];
  if (!w) return action;
  return count > 1 ? w[1](count) : w[0];
}

export function ReviewerActivityPanel({ q }: { q: ReturnType<typeof useDashboardOverview> }) {
  return (
    <Card title="Recent reviewer activity" description="Decisions recorded by people.">
      <PanelBody q={q} label="reviewer activity">
        {(data: DashboardOverview) =>
          !data.reviewer_activity?.length ? (
            <EmptyState title="No reviewer activity yet" />
          ) : (
            <ol aria-label="Recent reviewer activity" className="flex flex-col gap-3">
              {groupActivity(data.reviewer_activity).map((a, i) => (
                <li key={`${a.occurred_at}-${i}`} className="flex gap-3">
                  <span aria-hidden="true" className="mt-1.5 h-2 w-2 shrink-0 rounded-full bg-teal" />
                  <div className="min-w-0 text-body">
                    <p className="text-ink">
                      <span className="font-semibold">{a.actor_name ?? 'A reviewer'}</span> {activityText(a.action, a.count)}
                    </p>
                    <p className="text-meta text-ink-secondary">
                      <Link to={`/cases/${a.case_id}`} className={linkClass}>
                        {a.case_reference}
                      </Link>{' '}
                      · {timeAgo(a.occurred_at)}
                    </p>
                  </div>
                </li>
              ))}
            </ol>
          )
        }
      </PanelBody>
    </Card>
  );
}

/** Panels for the lower dashboard, each shown only when the role may see its data. */
export function OverviewPanels() {
  const me = useMe().data;
  const q = useDashboardOverview();
  const canCases = hasPermission(me, 'cases:read');
  const canReports = hasPermission(me, 'reports:read');
  const canDocs = hasPermission(me, 'documents:read');
  const canFindings = hasPermission(me, 'discrepancies:read');
  const third = [canDocs, canFindings, canCases].filter(Boolean).length;
  return (
    <>
      {(canCases || canReports) && (
        <div className="grid gap-4 lg:grid-cols-2">
          {canCases && <RecentCasesPanel q={q} />}
          {canReports && <RecentReportsPanel />}
        </div>
      )}
      {third > 0 && (
        <div className={`grid gap-4 ${third === 3 ? 'xl:grid-cols-3' : third === 2 ? 'lg:grid-cols-2' : ''}`}>
          {canDocs && <DocumentAnalysisPanel q={q} />}
          {canFindings && <OpenFindingsPanel q={q} />}
          {canCases && <ReviewerActivityPanel q={q} />}
        </div>
      )}
    </>
  );
}
