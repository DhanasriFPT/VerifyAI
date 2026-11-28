import { useQuery } from '@tanstack/react-query';
import { apiFetch, ApiError } from '../../../lib/api';
import type { InvitationSummary } from '../api';

export function deliveryLabel(inv: InvitationSummary): string {
  switch (inv.delivery_status) {
    case 'ACCEPTED_BY_PROVIDER':
      return 'Accepted by email provider';
    case 'DELIVERED':
      return 'Delivered';
    case 'CAPTURED_DEV':
      return 'Development mailbox only (not delivered)';
    case 'FAILED':
      return 'Failed';
    case 'PENDING':
      return 'Pending';
    case 'NOT_APPLICABLE':
      return 'Shared manually by HR (no email)';
    case 'UNKNOWN':
      return 'Not recorded';
    default:
      return '-';
  }
}

export function isSendFailure(error: unknown): boolean {
  return error instanceof ApiError && Boolean(error.problem?.type?.endsWith('invitation_send_failed'));
}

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

/** The case's candidate link (shared cache for the header and the link card). */
export function useInvitationLink(caseId: string, enabled = true) {
  return useQuery({
    queryKey: ['cases', 'invitation-link', caseId],
    queryFn: ({ signal }) => apiFetch<InvitationLink>(`/cases/${caseId}/invitation-link`, { signal }),
    retry: false,
    enabled,
  });
}
