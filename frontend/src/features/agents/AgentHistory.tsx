import { useQuery } from '@tanstack/react-query';
import { EmptyState, Skeleton, StatusBadge } from '../../design-system';
import { apiFetch } from '../../lib/api';
import { formatDateTime } from '../../lib/format';
import { problemMessage } from '../../lib/problems';
import { agentsKey, type AgentStatus } from './api';
import { AGENT_STATUS, checkName } from './presentation';

interface RunRecord {
  id: string;
  analysis_no: number;
  name: string;
  operation: 'RUN' | 'RETRY' | 'AUTO';
  provisional?: boolean;
  status: AgentStatus;
  output: string;
  agent_version: string;
  model: string | null;
  error: string | null;
  requested_by: string | null;
  completed_at: string;
  evidence: Array<{ document_id: string | null; field_id: string | null }>;
}

interface HumanRecord {
  finding_id: string;
  analysis_no: number;
  check: string;
  action: 'DECISION' | 'COMMENT' | 'ESCALATION';
  decision: 'STANDS' | 'CLEARED' | null;
  decision_label: string | null;
  override: boolean;
  reviewer: string | null;
  reason: string;
  recorded_at: string;
}

const ACTION = { DECISION: 'Decision', COMMENT: 'Comment', ESCALATION: 'Escalated' } as const;

/** Who ran which AI agent, and what people decided about its findings (read-only). */
export function AgentHistory({ caseId }: { caseId: string }) {
  const q = useQuery({
    queryKey: [...agentsKey(caseId), 'history'],
    queryFn: ({ signal }) => apiFetch<{ runs: RunRecord[]; human: HumanRecord[] }>(`/cases/${caseId}/agents/history`, { signal }),
  });
  if (q.isPending) return <Skeleton lines={3} label="Loading AI history" />;
  if (q.isError) return <p className="text-body text-ink-secondary">{problemMessage(q.error)}</p>;
  if (q.data.runs.length === 0) return <EmptyState title="The AI agents have not run yet" />;
  return (
    <div className="flex flex-col gap-4">
      <div>
        <h3 className="text-body font-semibold text-ink">Human decisions on AI findings</h3>
        {q.data.human.length === 0 ? (
          <p className="text-body text-ink-secondary">None yet.</p>
        ) : (
          <ol aria-label="Human decisions on AI findings" className="flex flex-col divide-y divide-border">
            {q.data.human.map((h, i) => (
              <li key={i} className="flex flex-wrap items-start justify-between gap-2 py-2">
                <div className="min-w-0">
                  <p className="text-body text-ink">
                    <span className="font-semibold">{checkName(h.check)}</span> · {ACTION[h.action]}
                    {h.decision_label && `: ${h.decision_label}`}
                  </p>
                  <p className="whitespace-pre-line text-body text-ink">{h.reason}</p>
                  <p className="text-meta text-ink-secondary">
                    {h.reviewer ?? 'Staff member'} · {formatDateTime(h.recorded_at)} · analysis {h.analysis_no}
                  </p>
                </div>
                {h.action === 'DECISION' && (
                  <StatusBadge tone={h.override ? 'review' : 'ok'} label={h.override ? 'Human override' : 'Finding accepted'} />
                )}
              </li>
            ))}
          </ol>
        )}
      </div>
      <div>
        <h3 className="text-body font-semibold text-ink">Agent runs</h3>
        <ol aria-label="Agent runs" className="flex flex-col divide-y divide-border">
          {q.data.runs.map((r) => (
            <li key={r.id} className="flex flex-wrap items-start justify-between gap-2 py-2">
              <div className="min-w-0">
                <p className="text-body font-semibold text-ink">{r.name}</p>
                <p className="text-body text-ink">{r.output}</p>
                <p className="text-meta text-ink-secondary">
                  Analysis {r.analysis_no} · {r.operation === 'AUTO' ? 'run automatically' : `${r.operation === 'RETRY' ? 'retried' : 'run'} by ${r.requested_by ?? 'a staff member'}`} ·{' '}
                  {r.provisional && 'early result, values not yet checked · '}
                  {formatDateTime(r.completed_at)} · {r.agent_version} · {r.model ?? 'fixed rules'} · {r.evidence.length} evidence reference(s)
                  {r.error && ` · error type ${r.error}`}
                </p>
              </div>
              <StatusBadge tone={AGENT_STATUS[r.status]?.tone ?? 'neutral'} label={AGENT_STATUS[r.status]?.label ?? r.status} />
            </li>
          ))}
        </ol>
      </div>
    </div>
  );
}
