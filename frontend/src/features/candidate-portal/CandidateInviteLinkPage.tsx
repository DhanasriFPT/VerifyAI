import { useEffect } from 'react';
import { Navigate, useParams } from 'react-router-dom';
import { Alert, Button, LoadingState } from '../../design-system';
import { ApiError } from '../../lib/api';
import { formatDateTime } from '../../lib/format';
import { useAcceptInvitation, useInvitationCheck } from './api';
import { PortalFrame } from './PortalFrame';

function errorText(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.status === 429) return 'Too many attempts. Please wait a few minutes and try again.';
    if (error.problem?.detail) return error.problem.detail;
  }
  return 'This link could not be opened right now. Please try again later.';
}

/**
 * Landing page for a candidate link shared by HR (WhatsApp, Teams, SMS...). The link is checked
 * first without being used (so chat link previews do not open a session); the candidate then
 * chooses Continue. Every state is decided by the API - this page only displays it.
 */
export function CandidateInviteLinkPage() {
  const { token = '' } = useParams();
  const check = useInvitationCheck(token);
  const accept = useAcceptInvitation();

  // Keep the token out of the browser history once it has been read from the address bar.
  useEffect(() => {
    if (token) window.history.replaceState(window.history.state, '', '/candidate/invite');
  }, [token]);

  if (accept.isSuccess) return <Navigate to="/candidate" replace />;

  const data = check.data;
  return (
    <PortalFrame organization={data?.state === 'VALID' ? (data.organization_name ?? undefined) : undefined}>
      <div aria-live="polite">
        {check.isPending && <LoadingState label="Checking your secure link" />}
        {check.isError && (
          <Alert tone="error" title="This link cannot be used">
            {errorText(check.error)}
          </Alert>
        )}
        {data && data.state !== 'VALID' && (
          <>
            <h1 className="mb-4 text-section text-ink">Background verification</h1>
            <Alert tone={data.state === 'ALREADY_SUBMITTED' ? 'info' : 'error'} title="This link cannot be used">
              {data.message}
            </Alert>
          </>
        )}
        {data?.state === 'VALID' && (
          <section className="rounded-lg border border-border bg-card p-6 shadow-card">
            <h1 className="text-section text-ink">Background Verification</h1>
            <p className="mt-3 text-body text-ink">
              You have been invited to provide information and documents for preliminary background verification
              {data.organization_name ? ` by ${data.organization_name}` : ''}.
            </p>
            <p className="mt-2 text-body text-ink-secondary">
              Before continuing, you will review and provide the required consent. Your information is used only for
              this verification.
            </p>
            {data.expires_at && (
              <p className="mt-2 text-meta text-ink-secondary">This link is valid until {formatDateTime(data.expires_at)}.</p>
            )}
            {accept.isError && (
              <Alert tone="error" title="This link cannot be used" className="mt-4">
                {errorText(accept.error)}
              </Alert>
            )}
            <div className="mt-6">
              <Button onClick={() => accept.mutate(token)} loading={accept.isPending}>
                Continue
              </Button>
            </div>
          </section>
        )}
      </div>
    </PortalFrame>
  );
}
