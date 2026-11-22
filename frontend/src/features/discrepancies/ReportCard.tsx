import { Link } from 'react-router-dom';
import { Card, ErrorState, LoadingState, OutcomeBadge, StatusBadge } from '../../design-system';
import { formatDateTime } from '../../lib/format';
import { linkClass } from '../../lib/linkStyles';
import { useReport } from './api';

/** Case-detail entry point to the preliminary report. HR sees approved reports only. */
export function ReportCard({ caseId }: { caseId: string }) {
  const q = useReport(caseId);
  return (
    <Card title="Preliminary report" description="Approved by an analyst before it is shared.">
      {q.isPending && <LoadingState compact label="Loading the report" />}
      {q.isError && <ErrorState onRetry={() => void q.refetch()} />}
      {q.isSuccess &&
        (q.data.report ? (
          <div className="flex flex-col gap-2">
            <div className="flex flex-wrap items-center gap-2">
              <OutcomeBadge outcome={q.data.report.outcome} />
              <StatusBadge
                tone={q.data.report.status === 'APPROVED' ? 'ok' : 'neutral'}
                label={q.data.report.status === 'APPROVED' ? 'Approved' : 'Draft'}
              />
            </div>
            <p className="text-meta text-ink-secondary">
              Version {q.data.report.version_no} ·{' '}
              {q.data.report.approved_at ? `approved ${formatDateTime(q.data.report.approved_at)}` : `generated ${formatDateTime(q.data.report.created_at)}`}
            </p>
            <Link to={`/cases/${caseId}/report`} className={linkClass}>
              Open preliminary report
            </Link>
          </div>
        ) : (
          <p className="text-body text-ink-secondary">No approved report yet.</p>
        ))}
    </Card>
  );
}
