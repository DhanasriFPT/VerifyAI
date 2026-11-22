import { useEffect, useRef } from 'react';
import { Navigate, useParams } from 'react-router-dom';
import { Alert, LoadingState } from '../../design-system';
import { ApiError } from '../../lib/api';
import { useAcceptInvitation, useOverview } from './api';
import { PortalFrame } from './PortalFrame';

function unavailableMessage(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.status === 429) return 'Too many attempts. Please wait a few minutes and try again.';
    if (error.problem?.detail) return error.problem.detail;
  }
  return 'This link could not be opened right now. Please try again later.';
}

/**
 * Landing page for the single-use invitation link. The token is sent to the API in the request
 * body (never in an API URL) and the browser history entry is replaced so it is not kept.
 */
export function CandidateInvitationPage() {
  const { token = '' } = useParams();
  const accept = useAcceptInvitation();
  const started = useRef(false);
  // If the link was already used but this browser still has a session, continue there.
  const existing = useOverview(accept.isError);
  const failed = accept.isError && !existing.isPending && !existing.data;

  useEffect(() => {
    if (started.current) return;
    started.current = true;
    accept.mutate(token);
  }, [token, accept]);

  if (accept.isSuccess || (accept.isError && existing.data)) return <Navigate to="/candidate" replace />;

  return (
    <PortalFrame>
      <h1 className="text-section text-ink">Preliminary background verification</h1>
      <div className="mt-4" aria-live="polite">
        {failed ? (
          <Alert tone="error" title="This link cannot be used">
            {unavailableMessage(accept.error)}
          </Alert>
        ) : (
          <LoadingState label="Opening your secure link" />
        )}
      </div>
    </PortalFrame>
  );
}
