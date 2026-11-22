import { Link } from 'react-router-dom';
import { Card, DetailList, EmptyState, ErrorState, LoadingState, OutcomeBadge, StatusBadge } from '../../design-system';
import { linkClass } from '../../lib/linkStyles';
import { CaseStatusBadge } from '../cases/CaseStatusBadge';
import { CODE_LABELS } from '../discrepancies/presentation';
import { useDashboardOverview, type DashboardOverview } from './api';

const QUALITY_LABELS: Record<string, { label: string; tone: 'ok' | 'review' | 'incomplete' | 'error' | 'neutral' }> = {
  READABLE: { label: 'Readable', tone: 'ok' },
  LOW_QUALITY: { label: 'Low quality', tone: 'review' },
  INCOMPLETE: { label: 'Incomplete', tone: 'incomplete' },
  UNREADABLE: { label: 'Unreadable', tone: 'error' },
  NOT_ANALYSED: { label: 'Not analysed yet', tone: 'neutral' },
};

function RecentCases({ rows }: { rows: NonNullable<DashboardOverview['recent_cases']> }) {
  return (
    <Card title="Recent cases" description="Most recently changed cases.">
      {rows.length === 0 ? (
        <EmptyState title="No cases yet" />
      ) : (
        <ul aria-label="Recent cases" className="flex flex-col divide-y divide-border">
          {rows.map((r) => (
            <li key={r.case_id} className="flex flex-wrap items-center justify-between gap-2 py-2">
              <div className="min-w-0">
                <Link to={`/cases/${r.case_id}`} className={linkClass}>
                  {r.case_reference}
                </Link>
                <p className="text-meta text-ink-secondary">{r.candidate_name}</p>
              </div>
              <div className="flex flex-wrap gap-2">
                <CaseStatusBadge status={r.status} />
                <OutcomeBadge outcome={r.preliminary_outcome} />
              </div>
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}

function DocumentQuality({ panel }: { panel: NonNullable<DashboardOverview['document_quality']> }) {
  return (
    <Card title="Document quality issues" description="Current documents of open cases, by automated reading quality.">
      <div className="flex flex-col gap-3">
        <ul aria-label="Document quality counts" className="flex flex-wrap gap-2">
          {Object.entries(QUALITY_LABELS).map(([key, p]) => (
            <li key={key}>
              <StatusBadge tone={p.tone} label={`${p.label}: ${panel.counts[key] ?? 0}`} />
            </li>
          ))}
        </ul>
        {panel.issues.length === 0 ? (
          <p className="text-body text-ink-secondary">No document quality issues in open cases.</p>
        ) : (
          <ul aria-label="Documents with quality issues" className="flex flex-col gap-1">
            {panel.issues.map((i) => (
              <li key={i.document_id} className="text-body text-ink">
                <Link to={`/cases/${i.case_id}/documents/${i.document_id}/review`} className={linkClass}>
                  {i.case_reference} · {i.document_label}
                </Link>{' '}
                <span className="text-meta text-ink-secondary">({QUALITY_LABELS[i.quality]?.label ?? i.quality})</span>
              </li>
            ))}
          </ul>
        )}
      </div>
    </Card>
  );
}

function OpenDiscrepancies({ panel }: { panel: NonNullable<DashboardOverview['open_discrepancies']> }) {
  const codes = Object.entries(panel.by_code);
  return (
    <Card title="Open discrepancies" description="Found by the comparison rules and not yet decided by an analyst.">
      <p className="text-body text-ink">
        <span className="text-section font-bold">{panel.total}</span> open in {panel.cases} case{panel.cases === 1 ? '' : 's'}
      </p>
      {codes.length > 0 && (
        <ul aria-label="Open discrepancies by type" className="mt-2 flex flex-col gap-1">
          {codes.map(([code, n]) => (
            <li key={code} className="flex justify-between gap-2 text-body text-ink">
              <span>{CODE_LABELS[code] ?? code}</span>
              <span className="font-semibold">{n}</span>
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}

function Processing({ panel }: { panel: NonNullable<DashboardOverview['processing_status']> }) {
  return (
    <Card title="Processing status" description="Automated document reading (preliminary).">
      <DetailList
        items={[
          ['Cases queued for reading', String(panel.cases_queued)],
          ['Oldest queued', panel.oldest_queued_minutes === null ? '-' : `${panel.oldest_queued_minutes} min`],
          ['Documents awaiting reading', String(panel.documents_awaiting_analysis)],
          ['Read in the last 7 days', String(panel.analyses_last_7_days_completed)],
          ['Read with errors (7 days)', String(panel.analyses_last_7_days_with_errors)],
          ['Could not be read (7 days)', String(panel.analyses_last_7_days_failed)],
        ]}
      />
    </Card>
  );
}

/** Panels the signed-in role may see (the API returns null for the others). */
export function OverviewPanels() {
  const q = useDashboardOverview();
  if (q.isPending) return <LoadingState compact label="Loading dashboard panels" />;
  if (q.isError) return <ErrorState title="Dashboard panels could not be loaded" onRetry={() => void q.refetch()} />;
  const o = q.data;
  return (
    <div className="grid gap-6 lg:grid-cols-2">
      {o.recent_cases && <RecentCases rows={o.recent_cases} />}
      {o.open_discrepancies && <OpenDiscrepancies panel={o.open_discrepancies} />}
      {o.document_quality && <DocumentQuality panel={o.document_quality} />}
      {o.processing_status && <Processing panel={o.processing_status} />}
    </div>
  );
}
