import { useEffect, useRef } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import { Card, ErrorState, LoadingState, PageHeader, useToast } from '../../design-system';
import { linkClass } from '../../lib/linkStyles';
import { problemMessage } from '../../lib/problems';
import { useZohoCallback } from './api';

/** States already sent (the authorisation code is single use; React may run effects twice). */
const handled = new Set<string>();

/**
 * Zoho redirects here after the consent screen. The page posts the one-time code and state to
 * the API with the normal session (the session cookie is not sent on Zoho's cross-site
 * redirect itself) and then returns to the Zoho People page.
 */
export function ZohoCallbackPage() {
  const [params] = useSearchParams();
  const navigate = useNavigate();
  const toast = useToast();
  const callback = useZohoCallback();
  const sent = useRef(false);
  const state = params.get('state');

  useEffect(() => {
    if (!state || sent.current || handled.has(state)) return;
    sent.current = true;
    handled.add(state);
    callback.mutate(
      { state, code: params.get('code'), accounts_server: params.get('accounts-server'), error: params.get('error') },
      {
        onSuccess: () => {
          toast.success('Zoho People connected', 'Test the connection to check that VerifyAI can read employee records.');
          navigate('/integrations/zoho', { replace: true });
        },
      },
    );
    // The code must be posted exactly once, on first render.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const failed = !state || callback.isError;
  return (
    <>
      <PageHeader title="Connecting Zoho People" />
      <Card>
        {!failed && <LoadingState label="Finishing the Zoho connection" />}
        {failed && (
          <ErrorState
            title="Zoho People was not connected"
            description={state ? problemMessage(callback.error) : 'The sign-in response from Zoho is incomplete. Start Connect again.'}
          >
            <Link to="/integrations/zoho" className={linkClass}>
              Back to Zoho People
            </Link>
          </ErrorState>
        )}
      </Card>
    </>
  );
}
