import { useState } from 'react';
import { Alert, Button, Checkbox, Modal, RadioGroup, Textarea } from '../../design-system';
import { fieldErrors, problemMessage } from '../../lib/problems';
import {
  useAddReviewNote,
  useRequestClarification,
  useResolve,
  type Discrepancy,
  type DiscrepancyReview,
  type FindingDecision,
  type NoteKind,
  type ResolutionType,
} from './api';
import { FINDING_DECISION, RESOLUTION_OPTIONS } from './presentation';

const MIN = 10;

/**
 * Record a human decision on one discrepancy: accept the finding (the difference stands) or
 * reject it (cleared), with a reason and a note. Without ``decision`` every reason is offered.
 */
export function ResolveModal({
  caseId,
  discrepancy,
  review,
  hasAdditionalEvidence,
  decision,
  onClose,
}: {
  caseId: string;
  discrepancy: Discrepancy;
  review: DiscrepancyReview;
  hasAdditionalEvidence: boolean;
  decision?: FindingDecision;
  onClose: () => void;
}) {
  const resolve = useResolve(caseId);
  const offered = RESOLUTION_OPTIONS.filter((o) => !decision || o.decision === decision);
  const current = review.resolution?.resolution;
  const [resolution, setResolution] = useState<string | undefined>(
    offered.some((o) => o.value === current) ? current : offered.length === 1 ? offered[0]?.value : undefined,
  );
  const [note, setNote] = useState('');
  const [touched, setTouched] = useState(false);
  const errors = fieldErrors(resolve.error);
  const noteError = touched && note.trim().length < MIN ? `Give a note of at least ${MIN} characters.` : errors.note;
  const options = offered.map(({ value, label, description }) => ({
    value,
    label,
    description,
    disabled: value === 'ADDITIONAL_EVIDENCE_RECEIVED' && !hasAdditionalEvidence,
  }));
  const meta = decision ? FINDING_DECISION[decision] : null;
  return (
    <Modal
      open
      onOpenChange={(o) => !o && onClose()}
      title={`${meta ? meta.action : 'Resolve'}: ${discrepancy.title}`}
      description={`${meta ? `${meta.description} ` : ''}Your decision and note are kept with the history of earlier decisions.`}
      footer={
        <>
          <Button variant="secondary" onClick={onClose}>
            Cancel
          </Button>
          <Button
            loading={resolve.isPending}
            onClick={() => {
              setTouched(true);
              if (!resolution || note.trim().length < MIN) return;
              resolve.mutate(
                { discrepancyId: discrepancy.id, resolution: resolution as ResolutionType, note: note.trim(), expectedVersion: review.history.length },
                { onSuccess: onClose },
              );
            }}
          >
            Save decision
          </Button>
        </>
      }
    >
      <div className="flex flex-col gap-4">
        <RadioGroup
          legend={decision ? 'Reason' : 'Resolution'}
          name="resolution"
          options={options}
          value={resolution}
          onChange={setResolution}
          required
          error={touched && !resolution ? 'Choose a resolution.' : errors.resolution}
        />
        <Textarea
          label="Note"
          hint="Describe what you checked. Use neutral wording: describe what differs, not the candidate."
          value={note}
          onChange={(e) => setNote(e.target.value)}
          required
          error={noteError}
        />
        {resolve.isError && !errors.note && !errors.resolution && <Alert tone="error">{problemMessage(resolve.error)}</Alert>}
      </div>
    </Modal>
  );
}

const NOTE_COPY: Record<NoteKind, { title: string; description: string; label: string; hint: string; submit: string }> = {
  COMMENT: {
    title: 'Add comment',
    description: 'An internal comment for the review team. It is not a decision and is never shown to the candidate.',
    label: 'Comment',
    hint: 'Use neutral wording: describe what you checked or what differs, not the candidate.',
    submit: 'Save comment',
  },
  ESCALATION: {
    title: 'Escalate',
    description: 'Refer this finding to an administrator. Until they record a decision it stays open and the report cannot be approved.',
    label: 'Reason for escalation',
    hint: 'Say what needs a second opinion. Use neutral wording. Never shown to the candidate.',
    submit: 'Escalate to administrator',
  },
};

/** Add an internal comment, or escalate a finding to an administrator. */
export function ReviewNoteModal({
  caseId,
  discrepancy,
  kind,
  onClose,
}: {
  caseId: string;
  discrepancy: Discrepancy;
  kind: NoteKind;
  onClose: () => void;
}) {
  const add = useAddReviewNote(caseId);
  const copy = NOTE_COPY[kind];
  const [note, setNote] = useState('');
  const [touched, setTouched] = useState(false);
  const errors = fieldErrors(add.error);
  const noteError = touched && note.trim().length < MIN ? `Write at least ${MIN} characters.` : errors.note;
  return (
    <Modal
      open
      onOpenChange={(o) => !o && onClose()}
      title={`${copy.title}: ${discrepancy.title}`}
      description={copy.description}
      footer={
        <>
          <Button variant="secondary" onClick={onClose}>
            Cancel
          </Button>
          <Button
            loading={add.isPending}
            onClick={() => {
              setTouched(true);
              if (note.trim().length < MIN) return;
              add.mutate({ discrepancyId: discrepancy.id, kind, note: note.trim() }, { onSuccess: onClose });
            }}
          >
            {copy.submit}
          </Button>
        </>
      }
    >
      <div className="flex flex-col gap-4">
        <Textarea label={copy.label} hint={copy.hint} value={note} onChange={(e) => setNote(e.target.value)} required rows={4} error={noteError} />
        {add.isError && !errors.note && <Alert tone="error">{problemMessage(add.error)}</Alert>}
      </div>
    </Modal>
  );
}

/** Ask the candidate to clarify selected discrepancies. They receive a new single-use link. */
export function ClarificationModal({
  caseId,
  discrepancies,
  onClose,
}: {
  caseId: string;
  discrepancies: Discrepancy[];
  onClose: () => void;
}) {
  const request = useRequestClarification(caseId);
  // The discrepancy the analyst started from is listed first and pre-selected.
  const [selected, setSelected] = useState<string[]>(discrepancies[0] ? [discrepancies[0].id] : []);
  const [message, setMessage] = useState('');
  const [touched, setTouched] = useState(false);
  const errors = fieldErrors(request.error);
  const messageError = touched && message.trim().length < MIN ? `Write a message of at least ${MIN} characters.` : errors.message;
  return (
    <Modal
      open
      onOpenChange={(o) => !o && onClose()}
      title="Request clarification from the candidate"
      description="The candidate sees only your message. They can reply and add documents through a new single-use link."
      footer={
        <>
          <Button variant="secondary" onClick={onClose}>
            Cancel
          </Button>
          <Button
            loading={request.isPending}
            onClick={() => {
              setTouched(true);
              if (selected.length === 0 || message.trim().length < MIN) return;
              request.mutate({ discrepancyIds: selected, message: message.trim() }, { onSuccess: onClose });
            }}
          >
            Send request
          </Button>
        </>
      }
    >
      <div className="flex flex-col gap-4">
        <fieldset className="flex flex-col gap-2">
          <legend className="mb-1 text-meta text-ink">Discrepancies this request is about</legend>
          {discrepancies.map((d) => (
            <Checkbox
              key={d.id}
              label={d.title}
              description={d.explanation}
              checked={selected.includes(d.id)}
              onChange={(e) => setSelected((s) => (e.target.checked ? [...s, d.id] : s.filter((x) => x !== d.id)))}
            />
          ))}
          {touched && selected.length === 0 && <p className="text-meta text-status-error">Select at least one discrepancy.</p>}
        </fieldset>
        <Textarea
          label="Message to the candidate"
          hint="Ask a neutral question about what differs. Do not include internal notes."
          value={message}
          onChange={(e) => setMessage(e.target.value)}
          required
          rows={5}
          error={messageError}
        />
        {request.isError && !errors.message && <Alert tone="error">{problemMessage(request.error)}</Alert>}
      </div>
    </Modal>
  );
}
