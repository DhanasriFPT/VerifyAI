import { Badge } from '../../design-system';
import { CASE_STATUS_LABELS, type CaseStatus } from './caseStatus';

/** Workflow status (neutral), distinct from the coloured preliminary-outcome badges. */
export function CaseStatusBadge({ status }: { status: CaseStatus }) {
  return <Badge variant={status === 'AI_PROCESSING' ? 'ai' : 'neutral'}>{CASE_STATUS_LABELS[status]}</Badge>;
}
