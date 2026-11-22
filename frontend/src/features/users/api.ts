import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { apiFetch } from '../../lib/api';
import type { RoleCode } from '../auth/types';

export type UserStatus = 'ACTIVE' | 'DISABLED' | 'INVITED';

export interface UserRow {
  id: string;
  email: string;
  full_name: string;
  status: UserStatus;
  roles: RoleCode[];
  last_login_at: string | null;
  created_at: string;
  invitation_expires_at: string | null;
}

export interface InvitationResult {
  user: UserRow;
  expires_at: string;
  /** DEVELOPMENT = saved to the local development mailbox, not delivered. */
  delivery_mode: 'DEVELOPMENT' | 'PROVIDER';
}

/** Roles an administrator can invite (the API rejects ADMIN and CANDIDATE). */
export const INVITABLE_ROLES = ['HR_RECRUITER', 'BGV_ANALYST', 'AUDITOR'] as const;
export type InvitableRole = (typeof INVITABLE_ROLES)[number];

const USERS_KEY = ['users', 'list'] as const;

export function useUsers() {
  return useQuery({
    queryKey: USERS_KEY,
    queryFn: ({ signal }) =>
      apiFetch<{ items: UserRow[]; next_cursor: string | null }>('/users?limit=100', { signal }),
  });
}

export function useInviteUser() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: { email: string; full_name: string; role: InvitableRole }) =>
      apiFetch<InvitationResult>('/users/invitations', { method: 'POST', body }),
    onSuccess: () => qc.invalidateQueries({ queryKey: USERS_KEY }),
  });
}

export function useUserCommand<T = UserRow>(command: 'disable' | 'enable' | 'invitation/resend') {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (userId: string) => apiFetch<T>(`/users/${userId}/${command}`, { method: 'POST' }),
    onSuccess: () => qc.invalidateQueries({ queryKey: USERS_KEY }),
  });
}
