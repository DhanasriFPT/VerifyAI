import * as Menu from '@radix-ui/react-dropdown-menu';
import {
  Ban,
  Briefcase,
  CalendarClock,
  CalendarPlus,
  ChevronDown,
  ListChecks,
  Mail,
  MessageSquare,
  MoreHorizontal,
  RefreshCw,
  ShieldCheck,
  UserCheck,
  UserCog,
  type LucideIcon,
} from 'lucide-react';
import { useState } from 'react';
import { Alert, Button, OutcomeBadge } from '../../../design-system';
import { formatDate } from '../../../lib/format';
import { problemMessage } from '../../../lib/problems';
import { hasPermission, useMe } from '../../auth/useAuth';
import { usePreliminaryReview, useReport } from '../../discrepancies/api';
import { ApproveModal } from '../../discrepancies/PreliminaryReportPage';
import { ClarificationModal } from '../../discrepancies/ReviewModals';
import { useCaseCommand, type CaseDetail } from '../api';
import { CaseStatusBadge } from '../CaseStatusBadge';
import { AssignModal, CancelCaseModal, InviteResult, RequirementsModal, type CaseDialog } from './CaseActionDialogs';
import { CaseProgress } from './CaseProgress';
import { isSendFailure } from './invitation';

const menuItem =
  'flex cursor-pointer items-center gap-2 rounded-md px-2 py-2 text-button text-ink outline-none data-[highlighted]:bg-canvas';

function Meta({ label, icon: Icon, children }: { label: string; icon: LucideIcon; children: React.ReactNode }) {
  return (
    <div className="relative min-w-0 pl-[42px]">
      <dt className="text-meta text-ink-secondary">
        <span aria-hidden="true" className="absolute left-0 top-0.5 flex h-8 w-8 items-center justify-center rounded-md bg-canvas text-navy">
          <Icon width={16} height={16} />
        </span>
        {label}
      </dt>
      <dd className="text-body font-medium text-ink [overflow-wrap:anywhere]">{children}</dd>
    </div>
  );
}

function initials(name: string): string {
  const parts = name.trim().split(/s+/);
  return ((parts[0]?.[0] ?? '') + (parts.length > 1 ? (parts[parts.length - 1]?.[0] ?? '') : '')).toUpperCase();
}

/**
 * Compact case header: who and what the case is, the preliminary status, assignments and the
 * main actions. Data comes from the cached case detail; review data is only loaded for roles
 * that can act on it (and is shared with the tabs through the query cache).
 */
export function CaseHeader({ c }: { c: CaseDetail }) {
  const me = useMe().data;
  const canReview = hasPermission(me, 'reviews:manage');
  const review = usePreliminaryReview(c.id, canReview && c.submitted_at !== null);
  const report = useReport(c.id, canReview && c.submitted_at !== null);
  const invite = useCaseCommand(c.id, 'invite');
  const [dialog, setDialog] = useState<CaseDialog | 'clarify' | 'approve'>(null);

  const can = (a: CaseDetail['allowed_actions'][number]) => c.allowed_actions.includes(a);
  const run = review.data?.run;
  const workspace = review.data?.review;
  const unresolved = run && workspace
    ? run.discrepancies.filter((d) => workspace.discrepancies.find((r) => r.discrepancy_id === d.id)?.state !== 'RESOLVED')
    : [];
  const canClarify = Boolean(workspace?.can_act && unresolved.length > 0);
  const approvable = report.data?.report?.can_approve ? report.data.report : null;
  const inviteLabel = can('invite') ? 'Send invitation' : 'Resend invitation';
  const moreItems = [can('edit_requirements'), can('assign'), can('cancel')].some(Boolean);
  const subtitle = [c.candidate.position, c.candidate.department, c.candidate.location].filter(Boolean).join(' • ');

  return (
    <div className="overflow-hidden rounded-lg border border-border bg-card shadow-card">
      <div className="flex flex-wrap items-start justify-between gap-4 px-4 pb-4 pt-5 md:px-6">
        <div className="flex min-w-0 items-center gap-4">
          <span
            aria-hidden="true"
            className="flex h-12 w-12 shrink-0 items-center justify-center rounded-full bg-navy text-[18px] font-semibold text-white sm:h-14 sm:w-14 sm:text-[20px]"
          >
            {initials(c.candidate.full_name)}
          </span>
          <div className="min-w-0">
            <h1 className="text-[26px] font-bold leading-8 text-ink">{c.candidate.full_name}</h1>
            <div className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1">
              <span className="inline-flex items-center rounded-md border border-border bg-canvas px-2 py-0.5 font-mono text-meta font-semibold text-navy">
                {c.case_reference}
              </span>
              {subtitle && <span className="text-body text-ink-secondary">{subtitle}</span>}
            </div>
            <div className="mt-2 flex flex-wrap items-center gap-2">
              <CaseStatusBadge status={c.status} />
              <OutcomeBadge outcome={c.preliminary_outcome} />
            </div>
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {(can('invite') || can('resend_invitation')) && (
            <Button loading={invite.isPending} onClick={() => invite.mutate(undefined)}>
              {can('invite') ? <Mail aria-hidden="true" width={16} height={16} /> : <RefreshCw aria-hidden="true" width={16} height={16} />}
              {inviteLabel}
            </Button>
          )}
          {canClarify && (
            <Button variant="secondary" onClick={() => setDialog('clarify')}>
              <MessageSquare aria-hidden="true" width={16} height={16} />
              Request Clarification
            </Button>
          )}
          {approvable && (
            <Button onClick={() => setDialog('approve')}>
              <ShieldCheck aria-hidden="true" width={16} height={16} />
              Send for Human Verification
            </Button>
          )}
          {moreItems && (
            <Menu.Root>
              <Menu.Trigger asChild>
                <Button variant="secondary" aria-label="More case actions">
                  <MoreHorizontal aria-hidden="true" width={16} height={16} />
                  More
                  <ChevronDown aria-hidden="true" width={14} height={14} />
                </Button>
              </Menu.Trigger>
              <Menu.Portal>
                <Menu.Content align="end" sideOffset={6} className="z-50 w-56 rounded-lg border border-border bg-card p-1 shadow-raised">
                  {can('edit_requirements') && (
                    <Menu.Item className={menuItem} onSelect={() => setDialog('requirements')}>
                      <ListChecks aria-hidden="true" width={16} height={16} />
                      Edit evidence
                    </Menu.Item>
                  )}
                  {can('assign') && (
                    <Menu.Item className={menuItem} onSelect={() => setDialog('assign')}>
                      <UserCog aria-hidden="true" width={16} height={16} />
                      Reassign
                    </Menu.Item>
                  )}
                  {can('cancel') && (
                    <Menu.Item className={menuItem} onSelect={() => setDialog('cancel')}>
                      <Ban aria-hidden="true" width={16} height={16} />
                      Cancel case
                    </Menu.Item>
                  )}
                </Menu.Content>
              </Menu.Portal>
            </Menu.Root>
          )}
        </div>
      </div>

      <dl className="grid grid-cols-2 gap-4 border-t border-border px-4 py-4 md:px-6 xl:grid-cols-4">
        <Meta label="Assigned HR" icon={Briefcase}>{c.assigned_hr?.full_name ?? 'Unassigned'}</Meta>
        <Meta label="BGV Analyst" icon={UserCheck}>{c.assigned_analyst?.full_name ?? 'Unassigned'}</Meta>
        <Meta label="Created" icon={CalendarPlus}>{formatDate(c.created_at)}</Meta>
        <Meta label="Due" icon={CalendarClock}>{formatDate(c.due_date)}</Meta>
      </dl>

      <div className="border-t border-border bg-canvas/60 px-4 py-4 md:px-6">
        <CaseProgress status={c.status} />
      </div>

      <div aria-live="polite" className="px-4 empty:hidden md:px-6 [&>div:last-child]:mb-4">
        {invite.isSuccess && (
          <div className="mt-3">
            <InviteResult result={invite.data.invitation} />
          </div>
        )}
        {invite.isError && (
          <div className="mt-3">
            {isSendFailure(invite.error) ? (
              <Alert tone="error" title="Invitation could not be sent.">
                <p>The email provider did not accept the message. The case status was not changed.</p>
                <Button variant="secondary" className="mt-2" loading={invite.isPending} onClick={() => invite.mutate(undefined)}>
                  <RefreshCw aria-hidden="true" width={16} height={16} />
                  Retry Invitation
                </Button>
              </Alert>
            ) : (
              <Alert tone="error">{problemMessage(invite.error)}</Alert>
            )}
          </div>
        )}
      </div>

      {dialog === 'cancel' && <CancelCaseModal c={c} open onOpenChange={(o) => !o && setDialog(null)} />}
      {dialog === 'requirements' && <RequirementsModal c={c} open onOpenChange={(o) => !o && setDialog(null)} />}
      {dialog === 'assign' && <AssignModal c={c} open onOpenChange={(o) => !o && setDialog(null)} />}
      {dialog === 'clarify' && <ClarificationModal caseId={c.id} discrepancies={unresolved} onClose={() => setDialog(null)} />}
      {dialog === 'approve' && approvable && <ApproveModal caseId={c.id} report={approvable} onClose={() => setDialog(null)} />}
    </div>
  );
}
