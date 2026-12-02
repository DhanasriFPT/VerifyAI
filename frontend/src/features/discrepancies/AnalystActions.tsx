import { useState } from 'react';
import { Button } from '../../design-system';
import type { Discrepancy, DiscrepancyReview, FindingDecision, NoteKind, ReviewWorkspace } from './api';
import { FINDING_DECISION } from './presentation';
import { ClarificationModal, ResolveModal, ReviewNoteModal } from './ReviewModals';

type Dialog = { kind: 'decide'; decision: FindingDecision } | { kind: 'note'; note: NoteKind } | { kind: 'clarify' };

/**
 * The BGV analyst's actions on one AI-assisted finding: accept, reject, request more information
 * (a clarification to the candidate), add an internal comment, escalate to an administrator.
 * Every action is recorded and audit logged by the API. Renders buttons only (no wrapper).
 */
export function AnalystActions({
  caseId,
  discrepancy: d,
  review: r,
  workspace,
  items,
}: {
  caseId: string;
  discrepancy: Discrepancy;
  review: DiscrepancyReview;
  workspace: ReviewWorkspace;
  /** All discrepancies of the run: offered alongside in a request for more information. */
  items: Discrepancy[];
}) {
  const [dialog, setDialog] = useState<Dialog | null>(null);
  if (!workspace.can_act) return null;
  const canDecide = r.can_decide ?? true;
  const states = new Map(workspace.discrepancies.map((x) => [x.discrepancy_id, x.state]));
  const withEvidence = workspace.clarifications.some((c) => c.attachments.length > 0 && c.discrepancy_ids.includes(d.id));
  const close = () => setDialog(null);
  return (
    <>
      {canDecide &&
        (['STANDS', 'CLEARED'] as const).map((decision) => (
          <Button
            key={decision}
            variant={decision === 'STANDS' ? 'secondary' : 'ghost'}
            aria-label={`${FINDING_DECISION[decision].action}: ${d.title}`}
            onClick={() => setDialog({ kind: 'decide', decision })}
          >
            {FINDING_DECISION[decision].action}
          </Button>
        ))}
      {r.state !== 'RESOLVED' && (
        <Button variant="ghost" aria-label={`Request more information: ${d.title}`} onClick={() => setDialog({ kind: 'clarify' })}>
          Request more information
        </Button>
      )}
      <Button variant="ghost" aria-label={`Add comment: ${d.title}`} onClick={() => setDialog({ kind: 'note', note: 'COMMENT' })}>
        Add comment
      </Button>
      {!r.escalated && (
        <Button variant="ghost" aria-label={`Escalate: ${d.title}`} onClick={() => setDialog({ kind: 'note', note: 'ESCALATION' })}>
          Escalate
        </Button>
      )}
      {r.escalated && !canDecide && (
        <p className="self-center text-meta text-ink-secondary">Escalated: an administrator records the decision.</p>
      )}

      {dialog?.kind === 'decide' && (
        <ResolveModal caseId={caseId} discrepancy={d} review={r} decision={dialog.decision} hasAdditionalEvidence={withEvidence} onClose={close} />
      )}
      {dialog?.kind === 'note' && <ReviewNoteModal caseId={caseId} discrepancy={d} kind={dialog.note} onClose={close} />}
      {dialog?.kind === 'clarify' && (
        <ClarificationModal
          caseId={caseId}
          discrepancies={[d, ...items.filter((x) => x.id !== d.id && states.get(x.id) !== 'RESOLVED')]}
          onClose={close}
        />
      )}
    </>
  );
}
