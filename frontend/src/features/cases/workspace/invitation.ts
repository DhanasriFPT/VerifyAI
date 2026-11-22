import { ApiError } from '../../../lib/api';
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
