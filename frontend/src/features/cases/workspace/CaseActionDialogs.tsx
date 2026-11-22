import { useState } from 'react';
import { Alert, Button, LoadingState, Modal, Select, Textarea } from '../../../design-system';
import { formatDateTime } from '../../../lib/format';
import { problemMessage } from '../../../lib/problems';
import { useCaseCommand, useCaseOptions, type CaseDetail, type EvidenceType, type InvitationSummary } from '../api';
import { EvidenceSelector } from '../EvidenceSelector';

/* Case administration dialogs (unchanged behaviour, moved from the former case page). */

export function CancelCaseModal({ c, open, onOpenChange }: { c: CaseDetail; open: boolean; onOpenChange: (o: boolean) => void }) {
  const [reason, setReason] = useState('');
  const [touched, setTouched] = useState(false);
  const cancel = useCaseCommand<{ reason: string }>(c.id, 'cancel');
  const tooShort = reason.trim().length < 5;
  return (
    <Modal
      open={open}
      onOpenChange={onOpenChange}
      title={`Cancel case ${c.case_reference}?`}
      description="Cancelling closes the case and revokes any open candidate invitation. This cannot be undone."
      footer={
        <>
          <Button variant="secondary" onClick={() => onOpenChange(false)}>
            Keep case
          </Button>
          <Button
            variant="danger"
            loading={cancel.isPending}
            onClick={() => {
              setTouched(true);
              if (!tooShort) cancel.mutate({ reason: reason.trim() }, { onSuccess: () => onOpenChange(false) });
            }}
          >
            Cancel case
          </Button>
        </>
      }
    >
      {cancel.isError && <Alert tone="error" className="mb-3">{problemMessage(cancel.error)}</Alert>}
      <Textarea
        label="Reason"
        required
        hint="Recorded on the case and in the audit log. Do not include personal identifiers."
        value={reason}
        onChange={(e) => setReason(e.target.value)}
        error={touched && tooShort ? 'Give a reason of at least 5 characters' : undefined}
        maxLength={500}
      />
    </Modal>
  );
}

export function RequirementsModal({ c, open, onOpenChange }: { c: CaseDetail; open: boolean; onOpenChange: (o: boolean) => void }) {
  const options = useCaseOptions(open);
  const [value, setValue] = useState<EvidenceType[]>(c.required_evidence.map((e) => e.document_type));
  const save = useCaseCommand<{ required_evidence: EvidenceType[] }>(c.id, 'requirements', 'PUT');
  return (
    <Modal
      open={open}
      onOpenChange={onOpenChange}
      size="lg"
      title="Edit required evidence"
      description="Required evidence can be changed until the invitation is sent."
      footer={
        <>
          <Button variant="secondary" onClick={() => onOpenChange(false)}>
            Discard
          </Button>
          <Button
            disabled={value.length === 0}
            loading={save.isPending}
            onClick={() => save.mutate({ required_evidence: value }, { onSuccess: () => onOpenChange(false) })}
          >
            Save evidence
          </Button>
        </>
      }
    >
      {save.isError && <Alert tone="error" className="mb-3">{problemMessage(save.error)}</Alert>}
      {options.isPending && <LoadingState compact label="Loading evidence types" />}
      {options.isSuccess && (
        <EvidenceSelector
          options={options.data.evidence_types}
          value={value}
          onChange={setValue}
          error={value.length === 0 ? 'Select at least one type of evidence' : undefined}
        />
      )}
    </Modal>
  );
}

export function AssignModal({ c, open, onOpenChange }: { c: CaseDetail; open: boolean; onOpenChange: (o: boolean) => void }) {
  const options = useCaseOptions(open);
  const [analyst, setAnalyst] = useState(c.assigned_analyst?.id ?? '');
  const [hr, setHr] = useState(c.assigned_hr?.id ?? '');
  const assign = useCaseCommand<{ assigned_analyst_id: string | null; assigned_hr_id?: string }>(c.id, 'assign');
  return (
    <Modal
      open={open}
      onOpenChange={onOpenChange}
      title="Reassign case"
      footer={
        <>
          <Button variant="secondary" onClick={() => onOpenChange(false)}>
            Discard
          </Button>
          <Button
            loading={assign.isPending}
            disabled={!hr}
            onClick={() =>
              assign.mutate(
                { assigned_analyst_id: analyst || null, assigned_hr_id: hr },
                { onSuccess: () => onOpenChange(false) },
              )
            }
          >
            Save assignment
          </Button>
        </>
      }
    >
      {assign.isError && <Alert tone="error" className="mb-3">{problemMessage(assign.error)}</Alert>}
      {options.isPending && <LoadingState compact label="Loading staff" />}
      {options.isSuccess && (
        <div className="flex flex-col gap-4">
          <Select
            label="Assigned analyst"
            placeholder="Unassigned"
            value={analyst}
            onChange={(e) => setAnalyst(e.target.value)}
            options={options.data.analysts.map((a) => ({ value: a.id, label: a.full_name }))}
          />
          <Select
            label="Assigned HR"
            required
            placeholder="Select HR recruiter"
            value={hr}
            onChange={(e) => setHr(e.target.value)}
            options={options.data.hr_recruiters.map((h) => ({ value: h.id, label: h.full_name }))}
          />
        </div>
      )}
    </Modal>
  );
}

export type CaseDialog = 'cancel' | 'requirements' | 'assign' | null;

/** The result of "Send invitation". Success is only claimed when a real provider accepted it. */
export function InviteResult({ result }: { result: InvitationSummary }) {
  if (result.delivery_mode === 'DEVELOPMENT')
    return (
      <Alert tone="warning" title="Email mode: DEVELOPMENT">
        The invitation email was generated and saved to the local development mailbox. It was not delivered to {result.sent_to}.
        Developers can inspect it with <code>python -m verifyai.cli dev-mailbox</code>.
      </Alert>
    );
  if (result.state === 'SENT' && result.delivery_status === 'ACCEPTED_BY_PROVIDER')
    return (
      <Alert tone="info" title="Invitation sent successfully">
        The email provider accepted the invitation for delivery to {result.sent_to}. The single-use link expires{' '}
        {formatDateTime(result.expires_at)}.
      </Alert>
    );
  return <Alert tone="error" title="Invitation could not be sent." />;
}
