export type RoleCode = 'ADMIN' | 'HR_RECRUITER' | 'BGV_ANALYST' | 'CANDIDATE' | 'AUDITOR';

export type Permission =
  | 'staff_portal:access'
  | 'dashboard:view'
  | 'queues:view'
  | 'candidates:read'
  | 'candidates:manage'
  | 'candidates:import'
  | 'cases:read'
  | 'cases:manage'
  | 'documents:read'
  | 'reviews:read'
  | 'reviews:manage'
  | 'discrepancies:read'
  | 'assistant:use'
  | 'chat:access'
  | 'chat:manage'
  | 'knowledge:manage'
  | 'reports:read'
  | 'users:read'
  | 'users:manage'
  | 'audit:read'
  | 'templates:read'
  | 'templates:manage'
  | 'integrations:read'
  | 'integrations:manage'
  | 'integrations:sync';

export interface Me {
  user: { id: string; email: string; full_name: string };
  organization: { id: string; name: string };
  roles: RoleCode[];
  permissions: Permission[];
}

export const ROLE_LABELS: Record<RoleCode, string> = {
  ADMIN: 'Administrator',
  HR_RECRUITER: 'HR / Recruiter',
  BGV_ANALYST: 'BGV Analyst',
  CANDIDATE: 'Candidate',
  AUDITOR: 'Auditor',
};
