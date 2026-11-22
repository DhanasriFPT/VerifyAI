import { useState } from 'react';
import { Alert, Button, Modal } from '../../design-system';
import { problemMessage } from '../../lib/problems';
import { useComparisonCommand } from './api';

/** Completes extraction review (the case moves to preliminary review and the rules run). */
export function CompleteReviewButton({ caseId, pendingValues }: { caseId: string; pendingValues: number }) {
  const [open, setOpen] = useState(false);
  const complete = useComparisonCommand(caseId, 'complete');
  return (
    <>
      <Button onClick={() => setOpen(true)} disabled={pendingValues > 0}>
        Complete extraction review
      </Button>
      {open && (
        <Modal
          open
          onOpenChange={(o) => {
            if (!o) {
              setOpen(false);
              complete.reset();
            }
          }}
          title="Complete extraction review?"
          description="The reviewed values are compared with what the candidate declared using fixed rules (no AI). The case moves to preliminary review and extracted fields can no longer be changed."
          footer={
            <>
              <Button variant="secondary" onClick={() => setOpen(false)}>
                Keep reviewing
              </Button>
              <Button loading={complete.isPending} onClick={() => complete.mutate(undefined, { onSuccess: () => setOpen(false) })}>
                Complete and compare
              </Button>
            </>
          }
        >
          {complete.isError && <Alert tone="error">{problemMessage(complete.error)}</Alert>}
        </Modal>
      )}
    </>
  );
}
