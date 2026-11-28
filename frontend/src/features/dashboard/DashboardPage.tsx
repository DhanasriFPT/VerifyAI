import {
  AlertTriangle,
  ArrowRight,
  Briefcase,
  CheckCircle2,
  CircleCheckBig,
  FileWarning,
  Info,
  Plus,
  Sparkles,
} from 'lucide-react';
import { Link } from 'react-router-dom';
import { Card, ErrorState, PageHeader, StatCard } from '../../design-system';
import { primaryLinkButton } from '../../lib/linkStyles';
import { hasPermission, useMe } from '../auth/useAuth';
import { OutcomeDonutChart } from '../reports/ReportCharts';
import { useDashboardOverview, useDashboardSummary, type DashboardSummary } from './api';
import { AttentionPanel, OverviewPanels } from './OverviewPanels';

interface NextAction {
  count: number;
  text: (n: number) => string;
  to: string;
}

const s = (n: number, one: string, many: string) => (n === 1 ? one : many);

/** What the signed-in person can usefully do next, from real counts only. */
function nextActions(summary: DashboardSummary, canReview: boolean, canManage: boolean): NextAction[] {
  const items: NextAction[] = [];
  if (canReview) {
    items.push(
      {
        count: summary.extraction_review,
        text: (n) => `Confirm extracted values in ${n} ${s(n, 'case', 'cases')}`,
        to: '/cases?status=EXTRACTION_REVIEW',
      },
      {
        count: summary.review_required,
        text: (n) => `Decide findings in ${n} open ${s(n, 'case', 'cases')}`,
        to: '/cases?view=open&outcome=REVIEW_REQUIRED',
      },
      {
        count: summary.documents_requiring_review,
        text: (n) => `${n} ${s(n, 'document needs', 'documents need')} a reviewer's look`,
        to: '/reviews',
      },
    );
  }
  if (canManage) {
    items.push(
      {
        count: summary.awaiting_consent,
        text: (n) => `${n} ${s(n, 'candidate has', 'candidates have')} not given consent yet`,
        to: '/cases?status=INVITED&status=CONSENT_PENDING',
      },
      {
        count: summary.awaiting_documents,
        text: (n) => `${n} ${s(n, 'candidate still needs', 'candidates still need')} to submit information or documents`,
        to: '/cases?status=INFORMATION_PENDING&status=DOCUMENTS_PENDING',
      },
      {
        count: summary.ready_for_human_verification,
        text: (n) => `${n} ${s(n, 'case is', 'cases are')} ready for authoritative verification`,
        to: '/cases?status=READY_FOR_AUTHORITATIVE_VERIFICATION',
      },
    );
  }
  if (canReview || canManage) {
    items.push({
      count: summary.clarification_pending,
      text: (n) => `${n} ${s(n, 'candidate is', 'candidates are')} answering a clarification`,
      to: '/cases?status=CLARIFICATION_REQUIRED',
    });
  }
  return items.filter((i) => i.count > 0).slice(0, 4);
}

function NextActions({ summary, canReview, canManage }: { summary?: DashboardSummary; canReview: boolean; canManage: boolean }) {
  if (!summary) return null;
  const actions = nextActions(summary, canReview, canManage);
  return (
    <Card title="Your next actions" description="Based on the current state of your organization's cases.">
      {actions.length === 0 ? (
        <p className="flex items-center gap-2 text-body text-ink">
          <CircleCheckBig aria-hidden="true" width={18} height={18} className="text-status-ok" />
          You're all caught up. Nothing needs your action right now.
        </p>
      ) : (
        <ul aria-label="Next actions" className="grid gap-2 md:grid-cols-2">
          {actions.map((a) => (
            <li key={a.to}>
              <Link
                to={a.to}
                className="focus-ring flex items-center justify-between gap-3 rounded-md border border-border px-4 py-3 text-body text-ink transition-colors hover:border-blue/40 hover:bg-canvas"
              >
                <span>{a.text(a.count)}</span>
                <ArrowRight aria-hidden="true" width={16} height={16} className="shrink-0 text-blue" />
              </Link>
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}

export function DashboardPage() {
  const me = useMe().data;
  const summary = useDashboardSummary();
  const overview = useDashboardOverview();
  const canReview = hasPermission(me, 'queues:view');
  const canManage = hasPermission(me, 'cases:manage');
  const canCases = hasPermission(me, 'cases:read');
  const d = summary.data;
  const loading = summary.isPending;
  const casesLink = (to: string) => (canCases ? to : undefined);

  return (
    <>
      <PageHeader
        title="Dashboard"
        description={`Welcome back${me?.user.full_name ? `, ${me.user.full_name}` : ''}. Here is what needs attention today.`}
        actions={
          canManage && (
            <Link to="/cases/new" className={primaryLinkButton}>
              <Plus aria-hidden="true" width={16} height={16} />
              Create BGV case
            </Link>
          )
        }
      />
      <div className="flex flex-col gap-6">
        {summary.isError ? (
          <Card>
            <ErrorState title="Case metrics could not be loaded" onRetry={() => void summary.refetch()} />
          </Card>
        ) : (
          <>
            <NextActions summary={d} canReview={canReview} canManage={canManage} />
            <section aria-labelledby="key-metrics">
              <h2 id="key-metrics" className="sr-only">
                Key metrics
              </h2>
              <div className="grid grid-cols-2 gap-4 md:grid-cols-3 xl:grid-cols-6">
                <StatCard label="Total cases" value={d?.total_cases} loading={loading} icon={Briefcase} hint="All except cancelled" to={casesLink('/cases')} />
                <StatCard label="Processing" value={d?.ai_processing} loading={loading} icon={Sparkles} accent="ai" hint="Documents being read" to={casesLink('/cases?status=AI_PROCESSING')} />
                <StatCard label="No mismatch detected" value={d?.no_mismatch_detected} loading={loading} icon={CheckCircle2} accent="ok" hint="Open cases" to={casesLink('/cases?view=open&outcome=NO_MISMATCH_DETECTED')} />
                <StatCard label="Review required" value={d?.review_required} loading={loading} icon={AlertTriangle} accent="review" hint="Open cases" to={casesLink('/cases?view=open&outcome=REVIEW_REQUIRED')} />
                <StatCard label="Incomplete" value={d?.incomplete} loading={loading} icon={Info} accent="incomplete" hint="Open cases" to={casesLink('/cases?view=open&outcome=INCOMPLETE')} />
                <StatCard label="Documents requiring review" value={d?.documents_requiring_review} loading={loading} icon={FileWarning} accent="review" hint="Values to confirm or reading issues" />
              </div>
            </section>
          </>
        )}

        {canCases && (
          <div className="grid gap-4 lg:grid-cols-3">
            <div className="lg:col-span-2">
              <AttentionPanel q={overview} viewAllTo={hasPermission(me, 'reviews:read') ? '/reviews' : '/cases?view=open'} />
            </div>
            {d && (
              <OutcomeDonutChart
                noun="case"
                title="Outcome of open cases"
                counts={{ NO_MISMATCH_DETECTED: d.no_mismatch_detected, REVIEW_REQUIRED: d.review_required, INCOMPLETE: d.incomplete }}
                subtitle="Open cases with a preliminary outcome. Preliminary only; not verification."
              />
            )}
          </div>
        )}
        <OverviewPanels />
      </div>
    </>
  );
}
