import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Check, Copy, Link2, RefreshCw, ShieldOff } from 'lucide-react';
import { useState } from 'react';
import { Alert, Button, DetailList, LoadingState, Modal, StatusBadge, type StatusTone } from '../../../design-system';
import { apiFetch, ApiError } from '../../../lib/api';
import { formatDateTime } from '../../../lib/format';
import { problemMessage } from '../../../lib/problems';
import { Block } from './shared';

export type LinkStatus = 'NONE' | 'ACTIVE' | 'USED' | 'EXPIRED' | 'REVOKED';

/** Mirrors backend InvitationLinkOut (modules/cases/invitation_links.py). */
export interface InvitationLink {
  case_id: string;
  status: LinkStatus;
  channel: 'MANUAL' | 'EMAIL' | null;
  invitation_url: string | null;
  created_at: string | null;
  created_by_name: string | null;
  expires_at: string | null;
  used_at: string | null;
  revoked_at: string | null;
  expiry_hours: number;
  can_manage: boolean;
  can_generate: boolean;
}

const STATUS: Record<LinkStatus, { tone: StatusTone; label: string }> = {
  NONE: { tone: 'neutral', label: 'No link generated' },
  ACTIVE: { tone: 'ok', label: 'Active' },
  USED: { tone: 'incomplete', label: 'Used - information submitted' },
  EXPIRED: { tone: 'review', label: 'Expired' },
  REVOKED: { tone: 'neutral', label: 'Revoked' },
};

function expiryText(hours: number): string {
  if (hours % 24 === 0) return `${hours / 24} day${hours === 24 ? '' : 's'}`;
  return `${hours} hour${hours === 1 ? '' : 's'}`;
}

function useInvitationLink(caseId: string) {
  return useQuery({
    queryKey: ['cases', 'invitation-link', caseId],
    queryFn: ({ signal }) => apiFetch<InvitationLink>(`/cases/${caseId}/invitation-link`, { signal }),
    retry: false,
  });
}

function useLinkCommand(caseId: string, action: '' | 'regenerate' | 'revoke') {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () =>
      apiFetch<InvitationLink>(`/cases/${caseId}/invitation-link${action ? `/${action}` : ''}`, { method: 'POST' }),
    onSuccess: (link) => {
      qc.setQueryData(['cases', 'invitation-link', caseId], link);
      // Generating can move a draft case to INVITED; the activity log gains entries.
      void qc.invalidateQueries({ queryKey: ['cases', 'detail', caseId] });
      void qc.invalidateQueries({ queryKey: ['cases', 'activity', caseId] });
      void qc.invalidateQueries({ queryKey: ['cases', 'list'] });
    },
  });
}

async function copyText(text: string): Promise<boolean> {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    return false;
  }
}

/**
 * HR/Admin: generate a secure candidate link and share it manually (WhatsApp, Teams, SMS...).
 * Works without any email configuration. The API decides every state; nothing is built here.
 */
export function CandidateLinkCard({ caseId }: { caseId: string }) {
  const link = useInvitationLink(caseId);
  const generate = useLinkCommand(caseId, '');
  const regenerate = useLinkCommand(caseId, 'regenerate');
  const revoke = useLinkCommand(caseId, 'revoke');
  const [copied, setCopied] = useState<'ok' | 'failed' | null>(null);
  const [confirm, setConfirm] = useState<'regenerate' | 'revoke' | null>(null);

  // Not a case this user manages (or no permission): the card is not shown.
  if (link.isError && link.error instanceof ApiError && [403, 404].includes(link.error.status)) return null;

  const data = link.data;
  const error = generate.error ?? regenerate.error ?? revoke.error;
  const busy = generate.isPending || regenerate.isPending || revoke.isPending;
  const active = data?.status === 'ACTIVE';

  const onCopy = async () => {
    if (!data?.invitation_url) return;
    setCopied((await copyText(data.invitation_url)) ? 'ok' : 'failed');
    window.setTimeout(() => setCopied(null), 4000);
  };

  return (
    <Block
      title="Candidate invitation link"
      className="lg:col-span-2"
      description="Generate a secure link and share it with the candidate yourself (WhatsApp, Teams, SMS or another channel). No email is needed."
    >
      {link.isPending && <LoadingState compact label="Loading candidate link" />}
      {link.isError && <Alert tone="error">{problemMessage(link.error)}</Alert>}
      {data && (
        <div className="flex flex-col gap-4">
          <DetailList
            items={[
              ['Status', <StatusBadge tone={STATUS[data.status].tone} label={STATUS[data.status].label} />],
              ...(data.status !== 'NONE'
                ? ([
                    ['Shared by', data.channel === 'EMAIL' ? 'Email invitation' : 'HR (manual link)'],
                    ['Created', `${formatDateTime(data.created_at, '-')}${data.created_by_name ? ` by ${data.created_by_name}` : ''}`],
                    ['Expires', formatDateTime(data.expires_at, '-')],
                    ...(data.used_at ? ([['Opened / used', formatDateTime(data.used_at)]] as Array<[string, string]>) : []),
                    ...(data.revoked_at ? ([['Revoked', formatDateTime(data.revoked_at)]] as Array<[string, string]>) : []),
                  ] as Array<[string, string | JSX.Element]>)
                : []),
            ]}
          />

          {active && data.invitation_url && (
            <div>
              <label htmlFor="candidate-link" className="mb-1 block text-button text-ink">
                Candidate Invitation Link
              </label>
              <div className="flex flex-col gap-2 sm:flex-row">
                <input
                  id="candidate-link"
                  readOnly
                  value={data.invitation_url}
                  onFocus={(e) => e.currentTarget.select()}
                  className="focus-ring h-10 min-w-0 flex-1 rounded-md border border-border-input bg-canvas px-3 font-mono text-meta text-ink"
                />
                <Button onClick={() => void onCopy()}>
                  {copied === 'ok' ? <Check aria-hidden="true" width={16} height={16} /> : <Copy aria-hidden="true" width={16} height={16} />}
                  Copy Link
                </Button>
              </div>
              <p className="mt-1 min-h-5 text-meta" role="status" aria-live="polite">
                {copied === 'ok' && <span className="text-status-ok">Link copied</span>}
                {copied === 'failed' && (
                  <span className="text-status-error">Could not copy automatically. Select the link and copy it.</span>
                )}
              </p>
              <p className="text-body text-ink-secondary">
                Share this secure link with the candidate. The link expires in {expiryText(data.expiry_hours)}.
              </p>
            </div>
          )}

          {active && data.channel === 'EMAIL' && (
            <p className="text-body text-ink-secondary">
              This case has an emailed invitation. Generate a candidate link to share it manually instead (the emailed link
              stops working).
            </p>
          )}

          {data.status === 'USED' && (
            <p className="text-body text-ink-secondary">The candidate has submitted their information. The link is closed.</p>
          )}

          {error && <Alert tone="error">{problemMessage(error)}</Alert>}

          {data.can_manage && (
            <div className="flex flex-wrap gap-2">
              {(!active || data.channel === 'EMAIL') && data.can_generate && (
                <Button loading={generate.isPending} disabled={busy} onClick={() => generate.mutate()}>
                  <Link2 aria-hidden="true" width={16} height={16} />
                  Generate Candidate Link
                </Button>
              )}
              {active && data.channel === 'MANUAL' && data.can_generate && (
                <Button variant="secondary" disabled={busy} onClick={() => setConfirm('regenerate')}>
                  <RefreshCw aria-hidden="true" width={16} height={16} />
                  Regenerate Link
                </Button>
              )}
              {active && (
                <Button variant="secondary" disabled={busy} onClick={() => setConfirm('revoke')}>
                  <ShieldOff aria-hidden="true" width={16} height={16} />
                  Revoke Link
                </Button>
              )}
            </div>
          )}
          {data.can_manage && !data.can_generate && data.status !== 'ACTIVE' && (
            <p className="text-meta text-ink-secondary">
              A new link can only be generated while the candidate still has steps to complete.
            </p>
          )}
        </div>
      )}

      <Modal
        open={confirm !== null}
        onOpenChange={(o) => !o && setConfirm(null)}
        title={confirm === 'revoke' ? 'Revoke candidate link?' : 'Regenerate candidate link?'}
        footer={
          <>
            <Button variant="secondary" onClick={() => setConfirm(null)}>
              Keep current link
            </Button>
            <Button
              loading={confirm === 'revoke' ? revoke.isPending : regenerate.isPending}
              onClick={() => {
                const cmd = confirm === 'revoke' ? revoke : regenerate;
                cmd.mutate(undefined, { onSettled: () => setConfirm(null) });
              }}
            >
              {confirm === 'revoke' ? 'Revoke Link' : 'Regenerate Link'}
            </Button>
          </>
        }
      >
        <p className="text-body text-ink">
          {confirm === 'revoke'
            ? 'The current link will stop working immediately and the candidate will be signed out. You can generate a new link later.'
            : 'The current link will stop working immediately and the candidate will be signed out. Share the new link with the candidate.'}
        </p>
      </Modal>
    </Block>
  );
}
