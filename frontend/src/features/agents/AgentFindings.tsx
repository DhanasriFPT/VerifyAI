import { Link } from 'react-router-dom';
import { AIBadge, Alert, EmptyState, Skeleton, StatusBadge } from '../../design-system';
import { linkClass } from '../../lib/linkStyles';
import { problemMessage } from '../../lib/problems';
import { AnalystActions } from '../discrepancies/AnalystActions';
import type { Discrepancy, ReviewWorkspace } from '../discrepancies/api';
import { ACTION_LABEL, FINDING_DECISION, REVIEW_STATE, REVIEW_STATUS_NOTE, confidenceText } from '../discrepancies/presentation';
import { useAgentAnalysis, type AgentEvidence, type AgentFinding } from './api';
import { FINDING_LABEL, checkName } from './presentation';

const NOT_AVAILABLE = <span className="italic text-ink-secondary">Not available</span>;

function joined(items: AgentEvidence[]) {
  const values = [...new Set(items.map((e) => e.value).filter((v): v is string => v !== null))];
  return values.length ? values.join(' / ') : null;
}

function Evidence({ caseId, e }: { caseId: string; e: AgentEvidence }) {
  const r = e.reference;
  return (
    <li className="rounded-md border border-border bg-canvas px-3 py-2">
      <p className="break-words text-body text-ink">
        <span className="font-semibold">{e.label}</span>
        {e.value !== null && `: ${e.value}`}
      </p>
      {r.evidence_text && (
        <p className="text-meta text-ink-secondary">
          Source text: &ldquo;{r.evidence_text}&rdquo;{r.page != null && ` (page ${r.page})`}
        </p>
      )}
      {r.review_status && REVIEW_STATUS_NOTE[r.review_status] && (
        <p className="text-meta text-ink-secondary">Value {REVIEW_STATUS_NOTE[r.review_status]}</p>
      )}
      {r.document_id && (
        <Link to={`/cases/${caseId}/documents/${r.document_id}/review`} className={`${linkClass} text-meta`}>
          Open original document
          <span className="sr-only">: {e.label}</span>
        </Link>
      )}
    </li>
  );
}

function Finding({
  caseId,
  f,
  workspace,
  discrepancies,
}: {
  caseId: string;
  f: AgentFinding;
  workspace: ReviewWorkspace | null;
  discrepancies: Discrepancy[];
}) {
  const d = discrepancies.find((x) => x.id === f.discrepancy_id);
  const review = workspace?.discrepancies.find((x) => x.discrepancy_id === f.discrepancy_id);
  const state = review ? REVIEW_STATE[review.state] : null;
  const label = FINDING_LABEL[f.label];
  const name = checkName(f.check);
  const confidence = f.confidence === null ? 'Not applicable' : confidenceText({ confidence: f.confidence, review_status: f.evidence.find((e) => e.source === 'DOCUMENT')?.reference.review_status ?? null });
  const declared = f.evidence.filter((e) => e.source === 'CANDIDATE_DECLARED');
  const documents = f.evidence.filter((e) => e.source === 'DOCUMENT');
  const decision = review?.resolution;
  return (
    <li className="rounded-lg border border-border bg-card p-4">
      <article aria-label={name}>
        <header className="flex flex-wrap items-start justify-between gap-2">
          <h3 className="text-card-title text-ink">{name}</h3>
          <div className="flex flex-wrap gap-2">
            <StatusBadge tone={label?.tone ?? 'neutral'} label={label?.label ?? f.label} />
            {state && <StatusBadge tone={state.tone} label={state.label} />}
          </div>
        </header>
        <dl className="mt-3 grid gap-3 sm:grid-cols-2">
          <div>
            <dt className="text-meta text-ink-secondary">Candidate value</dt>
            <dd className="break-words text-body text-ink">{joined(declared) ?? NOT_AVAILABLE}</dd>
          </div>
          <div>
            <dt className="text-meta text-ink-secondary">Extracted value</dt>
            <dd className="break-words text-body text-ink">{joined(documents) ?? NOT_AVAILABLE}</dd>
          </div>
          <div>
            <dt className="text-meta text-ink-secondary">Reason</dt>
            <dd className="text-body text-ink">{f.explanation}</dd>
          </div>
          <div>
            <dt className="text-meta text-ink-secondary">Confidence</dt>
            <dd className="text-body text-ink">{confidence}</dd>
          </div>
        </dl>
        {f.recommendation && (
          <p className="mt-2 text-meta text-ink-secondary">
            Suggested next step: {ACTION_LABEL[f.recommendation] ?? checkName(f.recommendation)}
          </p>
        )}
        <p className="mt-3 text-meta font-semibold text-ink-secondary">Evidence</p>
        <ul aria-label={`Evidence for ${name}`} className="mt-1 flex flex-col gap-2">
          {f.evidence.map((e, i) => (
            <Evidence key={i} caseId={caseId} e={e} />
          ))}
        </ul>
        {decision && (
          <p className="mt-3 text-body text-ink">
            <span className="font-semibold">
              {decision.finding_decision ? `${FINDING_DECISION[decision.finding_decision].label} · ` : ''}
              {decision.label}
            </span>
            {': '}
            {decision.note}
            <span className="text-meta text-ink-secondary"> ({decision.resolved_by_name ?? 'Analyst'})</span>
          </p>
        )}
        {d && review && workspace ? (
          workspace.can_act && (
            <div className="mt-3 flex flex-wrap gap-2 border-t border-border pt-3">
              <AnalystActions caseId={caseId} discrepancy={d} review={review} workspace={workspace} items={discrepancies} />
            </div>
          )
        ) : (
          <p className="mt-3 text-meta text-ink-secondary">
            {f.discrepancy_id ? 'This finding is from an earlier comparison.' : 'For information only. No decision is needed.'}
          </p>
        )}
      </article>
    </li>
  );
}

/**
 * The combined findings of the AI agents, with everything the analyst needs to decide. The
 * actions are the existing review actions: a decision here is the decision on the Findings tab.
 */
export function AgentFindings({
  caseId,
  workspace,
  discrepancies,
}: {
  caseId: string;
  workspace: ReviewWorkspace | null;
  discrepancies: Discrepancy[];
}) {
  const q = useAgentAnalysis(caseId);
  if (q.isPending) return <Skeleton lines={3} label="Loading AI findings" />;
  if (q.isError) return <p className="text-body text-ink-secondary">{problemMessage(q.error)}</p>;
  const run = q.data.agents.find((a) => a.agent === 'DISCREPANCY')?.run ?? null;
  if (!run) return <EmptyState title="The AI agents have not run yet" description="Their findings appear here after the AI analysis." />;
  return (
    <div className="flex flex-col gap-4">
      <Alert tone="ai">{q.data.notice}</Alert>
      <p className="flex flex-wrap items-center gap-2 text-body text-ink">
        <AIBadge />
        <span>{run.summary} These are recommendations. A person makes every decision.</span>
      </p>
      {run.outdated && <Alert tone="warning">The case information changed after this analysis. Run the AI analysis again.</Alert>}
      {run.status === 'ERROR' ? null : run.findings.length === 0 ? (
        <EmptyState title="No differences or missing documents were found" />
      ) : (
        <ol aria-label="AI findings" className="flex flex-col gap-4">
          {run.findings.map((f) => (
            <Finding key={f.id} caseId={caseId} f={f} workspace={workspace} discrepancies={discrepancies} />
          ))}
        </ol>
      )}
    </div>
  );
}
