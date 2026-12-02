import { RuleAssessment, SeverityBadge } from './RuleAssessment';
import { FileText, ListChecks, MessageSquare, UserRound } from 'lucide-react';
import { Link } from 'react-router-dom';
import { AIBadge, Badge, StatusBadge } from '../../design-system';
import { formatDateTime } from '../../lib/format';
import { linkClass } from '../../lib/linkStyles';
import type { Discrepancy, DiscrepancyReview, EvidenceRef, Explanation, ReviewWorkspace } from './api';
import { AnalystActions } from './AnalystActions';
import { CODE_LABELS, FINDING_DECISION, IMPACT, REVIEW_STATE, REVIEW_STATUS_NOTE, confidenceText } from './presentation';

function EvidenceItem({ caseId, e }: { caseId: string; e: EvidenceRef }) {
  const Icon = e.source === 'DOCUMENT' ? FileText : e.source === 'REQUIREMENT' ? ListChecks : UserRound;
  return (
    <li className="flex gap-2 rounded-md border border-border bg-canvas px-3 py-2">
      <Icon aria-hidden="true" width={16} height={16} className="mt-0.5 shrink-0 text-ink-secondary" />
      <div className="min-w-0 text-body">
        <p className="text-ink">
          <span className="font-semibold">{e.label}</span>
          {e.value !== null && (
            <>
              : <span className="break-words">{e.value}</span>
            </>
          )}
        </p>
        {e.evidence_text && (
          <p className="text-meta text-ink-secondary">
            Source text: &ldquo;{e.evidence_text}&rdquo;{e.page !== null && ` (page ${e.page})`}
          </p>
        )}
        {e.review_status && REVIEW_STATUS_NOTE[e.review_status] && (
          <p className="text-meta text-ink-secondary">Value {REVIEW_STATUS_NOTE[e.review_status]}</p>
        )}
        {e.source === 'DOCUMENT' && e.value !== null && e.confidence != null && (
          <p className="text-meta text-ink-secondary">Extraction confidence: {confidenceText(e)}</p>
        )}
        {e.document_id && (
          <Link to={`/cases/${caseId}/documents/${e.document_id}/review`} className={`${linkClass} text-meta`}>
            Open {e.label.toLowerCase()}
          </Link>
        )}
      </div>
    </li>
  );
}

/** AI (or template) wording, always labelled with how it was produced. */
export function ExplanationBlock({ explanation, label = 'AI explanation' }: { explanation: Explanation; label?: string }) {
  const ai = explanation.source === 'AI';
  return (
    <figure className="rounded-md border border-ai-border bg-ai-bg px-3 py-2">
      <figcaption className="mb-1 flex flex-wrap items-center gap-2 text-meta text-ink-secondary">
        {ai ? <AIBadge label="AI-generated" /> : <Badge>Standard wording</Badge>}
        <span>{label}</span>
        <span>
          · {ai ? `${explanation.provider}:${explanation.model_id}` : 'AI output unavailable or not accepted'} · {explanation.prompt_version}
        </span>
      </figcaption>
      <p className="text-body text-ink">{explanation.text}</p>
    </figure>
  );
}

function Decision({ review }: { review: DiscrepancyReview }) {
  if (!review.resolution) return null;
  const r = review.resolution;
  return (
    <div className="rounded-md border border-border px-3 py-2">
      <p className="text-body text-ink">
        {r.finding_decision && <span className="font-semibold">{FINDING_DECISION[r.finding_decision].label} · </span>}
        <span className="font-semibold">Decision: {r.label}</span>
        <span className="text-meta text-ink-secondary">
          {' '}
          · {r.resolved_by_name ?? 'Analyst'} · {formatDateTime(r.created_at)} · version {r.version_no}
        </span>
      </p>
      <p className="mt-1 whitespace-pre-line text-body text-ink">{r.note}</p>
      {review.history.length > 1 && (
        <details className="mt-2">
          <summary className="focus-ring cursor-pointer rounded-sm text-meta text-ink-secondary">
            Earlier decisions ({review.history.length - 1})
          </summary>
          <ol aria-label="Earlier decisions" className="mt-1 flex flex-col gap-1">
            {review.history.slice(1).map((h) => (
              <li key={h.id} className="text-meta text-ink-secondary">
                Version {h.version_no}: {h.label} by {h.resolved_by_name ?? 'Analyst'}, {formatDateTime(h.created_at)} - {h.note}
              </li>
            ))}
          </ol>
        </details>
      )}
    </div>
  );
}

/** Internal comments and escalations on a finding, newest first. */
function Notes({ review }: { review: DiscrepancyReview }) {
  const notes = review.notes ?? [];
  if (notes.length === 0) return null;
  return (
    <div className="rounded-md border border-border px-3 py-2">
      <p className="text-meta font-semibold text-ink-secondary">Comments and escalations (internal)</p>
      <ol aria-label="Comments and escalations" className="mt-1 flex flex-col gap-2">
        {notes.map((n) => (
          <li key={n.id} className="text-body text-ink">
            <p className="text-meta text-ink-secondary">
              <span className="font-semibold text-ink">{n.label}</span> · {n.created_by_name ?? 'Analyst'} · {formatDateTime(n.created_at)}
            </p>
            <p className="whitespace-pre-line">{n.note}</p>
          </li>
        ))}
      </ol>
    </div>
  );
}

/** Findings of the deterministic rules, with evidence, AI explanation and human review. */
export function DiscrepancyList({
  caseId,
  items,
  review,
}: {
  caseId: string;
  items: Discrepancy[];
  review?: ReviewWorkspace | null;
}) {
  const byId = new Map(review?.discrepancies.map((r) => [r.discrepancy_id, r]));
  return (
    <>
      <ol aria-label="Discrepancies" className="flex flex-col gap-4">
        {items.map((d) => {
          const impact = IMPACT[d.impact];
          const r = byId.get(d.id);
          const state = r ? REVIEW_STATE[r.state] : null;
          const requests = r?.clarification_request_ids.length ?? 0;
          return (
            <li key={d.id} className="rounded-lg border border-border bg-card p-4">
              <article aria-label={d.title}>
                <header className="flex flex-wrap items-start justify-between gap-2">
                  <div>
                    <h3 className="text-card-title text-ink">{d.title}</h3>
                    <div className="mt-1 flex flex-wrap gap-2">
                      <Badge>{CODE_LABELS[d.code] ?? d.code}</Badge>
                      <Badge>Rule {d.rule_id}</Badge>
                      {requests > 0 && (
                        <Badge>
                          <MessageSquare aria-hidden="true" width={12} height={12} className="mr-1 inline" />
                          Clarification requested
                        </Badge>
                      )}
                    </div>
                  </div>
                  <div className="flex flex-wrap gap-2">
                    <SeverityBadge severity={d.severity} />
                    <StatusBadge tone={impact.tone} label={impact.label} />
                    {state && <StatusBadge tone={state.tone} label={state.label} />}
                  </div>
                </header>
                <p className="mt-3 text-meta font-semibold text-ink-secondary">AI-assisted finding and reason</p>
                <p className="mt-1 text-body text-ink">{d.explanation}</p>
                <RuleAssessment d={d} />
                {r?.explanation && (
                  <div className="mt-3">
                    <ExplanationBlock explanation={r.explanation} />
                  </div>
                )}
                <p className="mt-3 text-meta font-semibold text-ink-secondary">Evidence and extracted values</p>
                <ul aria-label={`Evidence for ${d.title}`} className="mt-1 flex flex-col gap-2">
                  {d.evidence.map((e, i) => (
                    <EvidenceItem key={`${d.id}-${i}`} caseId={caseId} e={e} />
                  ))}
                </ul>
                {r && (
                  <div className="mt-3 flex flex-col gap-2">
                    <Decision review={r} />
                    <Notes review={r} />
                  </div>
                )}
                {review?.can_act && r && (
                  <div className="mt-3 flex flex-wrap gap-2 border-t border-border pt-3">
                    <AnalystActions caseId={caseId} discrepancy={d} review={r} workspace={review} items={items} />
                    <Link
                      to={`/cases/${caseId}/assistant?discrepancy=${d.id}`}
                      className={`${linkClass} self-center`}
                      aria-label={`Ask the assistant about: ${d.title}`}
                    >
                      Ask the assistant
                    </Link>
                  </div>
                )}
              </article>
            </li>
          );
        })}
      </ol>
    </>
  );
}
