import { AlertCircle, CheckCircle2, CircleDashed, CircleSlash, Play, RotateCcw } from 'lucide-react';
import { AIBadge, Alert, Badge, Button, Skeleton, StatusBadge, type StatusTone } from '../../design-system';
import { formatDateTime } from '../../lib/format';
import { problemMessage } from '../../lib/problems';
import { hasPermission, useMe } from '../auth/useAuth';
import { Block, Stats } from '../cases/workspace/shared';
import type { WorkspaceTab } from '../cases/workspace/tabs';
import { useAgentAnalysis, useRetryAgent, useRunAgents, type AgentInfo } from './api';
import { AGENT_STATUS, FINDING_LABEL, PRIORITY_LABEL, checkName } from './presentation';

interface Check {
  check: string;
  status: string;
}
interface ReadDocument {
  submitted_as: string;
  readable: boolean;
  warnings: Array<{ message: string }>;
}

const ICON: Record<string, { icon: typeof CheckCircle2; className: string }> = {
  COMPLETED: { icon: CheckCircle2, className: 'text-status-ok' },
  INSUFFICIENT_EVIDENCE: { icon: CircleSlash, className: 'text-status-incomplete' },
  SKIPPED: { icon: CircleSlash, className: 'text-ink-secondary' },
  ERROR: { icon: AlertCircle, className: 'text-status-error' },
};

function statusOf(a: AgentInfo): { label: string; tone: StatusTone; detail: string } {
  if (a.run) {
    const s = AGENT_STATUS[a.run.status];
    return { label: s?.label ?? a.run.status, tone: s?.tone ?? 'neutral', detail: a.run.summary };
  }
  if (!a.available) return { label: 'Not available', tone: 'neutral', detail: '' };
  if (a.decision === 'WAITING_FOR_REVIEW') return { label: 'Waiting', tone: 'neutral', detail: a.reason };
  return { label: 'Not run yet', tone: 'neutral', detail: '' };
}

function Details({ a }: { a: AgentInfo }) {
  const checks = (a.run?.output.checks ?? []) as Check[];
  const documents = (a.run?.output.documents ?? []) as ReadDocument[];
  // Until the comparison has run, the findings are shown only here.
  const early = a.run?.provisional ? a.run.findings : [];
  if (checks.length === 0 && documents.length === 0 && early.length === 0) return null;
  return (
    <details className="mt-1">
      <summary className="focus-ring cursor-pointer rounded-sm text-meta text-ink-secondary">Details: {a.name}</summary>
      <ul className="mt-1 flex flex-col gap-1">
        {checks.map((c, i) => (
          <li key={`c${i}`} className="flex flex-wrap items-center gap-2 text-meta text-ink">
            {checkName(c.check)}
            <StatusBadge tone={FINDING_LABEL[c.status]?.tone ?? 'neutral'} label={FINDING_LABEL[c.status]?.label ?? checkName(c.status)} />
          </li>
        ))}
        {early.map((f) => (
          <li key={f.id} className="text-meta text-ink">{f.explanation}</li>
        ))}
        {documents.map((d, i) => (
          <li key={`d${i}`} className="text-meta text-ink">
            {checkName(d.submitted_as)}: {d.readable ? 'readable' : 'could not be read'}
            {d.warnings.length > 0 && ` - ${d.warnings.map((w) => w.message).join(' ')}`}
          </li>
        ))}
      </ul>
    </details>
  );
}

/** The AI agents of a case: what each one did, the overall result, run and retry. */
export function AiAnalysisCard({ caseId, go }: { caseId: string; go: (tab: WorkspaceTab) => void }) {
  const { data: me } = useMe();
  const allowed = hasPermission(me, 'discrepancies:read');
  const q = useAgentAnalysis(caseId, allowed);
  const run = useRunAgents(caseId);
  const retry = useRetryAgent(caseId);
  if (!allowed) return null;

  const title = 'AI Analysis';
  if (q.isPending) return <Block title={title}><Skeleton lines={4} label="Loading the AI analysis" /></Block>;
  if (q.isError) return <Block title={title}><p className="text-body text-ink-secondary">{problemMessage(q.error)}</p></Block>;

  const { agents, can_run, notice } = q.data;
  const of = (t: AgentInfo['agent']) => agents.find((a) => a.agent === t)?.run ?? null;
  const combined = of('DISCREPANCY');
  const counts = combined?.status === 'COMPLETED' ? (combined.output.counts as Record<string, number> | undefined) : undefined;
  const priorityRun = of('REVIEW_PRIORITY');
  const priority = priorityRun?.status === 'COMPLETED' ? priorityRun.output : null;
  const ran = agents.some((a) => a.run);
  const provisional = agents.some((a) => a.run?.provisional);
  const outdated = agents.some((a) => a.run?.outdated);
  const last = agents.reduce<string | null>((m, a) => (a.run && (!m || a.run.completed_at > m) ? a.run.completed_at : m), null);
  const busy = run.isPending || retry.isPending;
  const error = run.error ?? retry.error;

  return (
    <Block
      title={title}
      description={last ? `Last run ${formatDateTime(last)}` : 'The agents compare the submitted evidence. People make every decision.'}
      tone="ai"
      actions={
        can_run && (
          <Button variant={ran ? 'secondary' : 'primary'} loading={run.isPending} disabled={busy} onClick={() => { retry.reset(); run.mutate(null); }}>
            <Play aria-hidden="true" width={16} height={16} />
            {ran ? 'Run again' : 'Run AI analysis'}
          </Button>
        )
      }
    >
      <div className="flex flex-col gap-4">
        <div className="flex flex-wrap items-center gap-2">
          <AIBadge />
          <p className="text-meta text-ink-secondary">{notice}</p>
        </div>
        {error && <Alert tone="error">{problemMessage(error)}</Alert>}
        {outdated && <Alert tone="warning">The case information changed after the last analysis. Run it again to update the results.</Alert>}
        {q.data.values_unchecked && !provisional && (
          <Alert tone="warning">
            Values were accepted automatically and not checked by a person. A scan can be misread: compare every difference with the original document.
          </Alert>
        )}
        {provisional && (
          <Alert tone="warning">
            Early results: values not yet checked by a person. A scan can be misread. The agents run again by themselves after the values are checked.
          </Alert>
        )}
        <ul aria-label="AI agents" className="flex flex-col divide-y divide-border">
          {agents.map((a) => {
            const s = statusOf(a);
            const view = ICON[a.run?.status ?? ''] ?? { icon: CircleDashed, className: 'text-ink-secondary' };
            const Icon = view.icon;
            return (
              <li key={a.agent} className="flex flex-wrap items-start justify-between gap-2 py-2">
                <div className="flex min-w-0 gap-2">
                  <Icon aria-hidden="true" width={18} height={18} className={`mt-0.5 shrink-0 ${view.className}`} />
                  <div className="min-w-0">
                    <p className="text-body font-semibold text-ink">{a.name}</p>
                    {s.detail && <p className="text-meta text-ink-secondary">{s.detail}</p>}
                    <Details a={a} />
                  </div>
                </div>
                <div className="flex flex-wrap items-center gap-2">
                  <StatusBadge tone={s.tone} label={s.label} />
                  {a.can_retry && (
                    <Button
                      variant="ghost"
                      aria-label={`Retry: ${a.name}`}
                      loading={retry.isPending && retry.variables === a.agent}
                      disabled={busy}
                      onClick={() => { run.reset(); retry.mutate(a.agent); }}
                    >
                      <RotateCcw aria-hidden="true" width={16} height={16} />
                      Retry
                    </Button>
                  )}
                </div>
              </li>
            );
          })}
        </ul>
        {counts && (
          <div className="flex flex-col gap-3">
            <h3 className="text-body font-semibold text-ink">Overall</h3>
            <Stats
              label="Overall AI analysis"
              items={[
                { label: 'Discrepancies', value: counts.DISCREPANCY ?? 0 },
                { label: 'Minor variations', value: counts.MINOR_VARIATION ?? 0 },
                { label: 'Missing evidence', value: counts.MISSING_EVIDENCE ?? 0 },
                { label: 'Not enough information', value: counts.INSUFFICIENT_INFORMATION ?? 0 },
              ]}
            />
            <div>
              <p className="text-body text-ink">
                Review priority: <Badge>{priority ? (PRIORITY_LABEL[String(priority.review_priority)] ?? 'Not available') : 'Not available'}</Badge>
              </p>
              {priority && (
                <p className="text-meta text-ink-secondary">
                  {(priority.reasons as string[]).join(' ')} {String(priority.note)}
                </p>
              )}
            </div>
            {!provisional && <div className="flex flex-wrap gap-2">
              <Button variant="secondary" onClick={() => go('evidence')}>View Evidence Matrix</Button>
              <Button onClick={() => go('human-review')}>Review AI Findings</Button>
            </div>}
          </div>
        )}
      </div>
    </Block>
  );
}
