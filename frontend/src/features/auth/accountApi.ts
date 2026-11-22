import { useMutation, useQueryClient } from '@tanstack/react-query';
import { apiFetch } from '../../lib/api';
import type { Me } from './types';
import { ME_KEY } from './useAuth';

export interface RegisterOrganizationBody {
  organization_name: string;
  company_domain: string;
  admin_name: string;
  work_email: string;
  password: string;
}

interface AccountMessage {
  message: string;
}

/** Registers an organization; the API signs the new user in as its administrator. */
export function useRegisterOrganization() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: RegisterOrganizationBody) =>
      apiFetch<Me>('/auth/register-organization', { method: 'POST', body }),
    onSuccess: (me) => {
      qc.clear();
      qc.setQueryData(ME_KEY, me);
    },
  });
}

export function useForgotPassword() {
  return useMutation({
    mutationFn: (email: string) =>
      apiFetch<AccountMessage>('/auth/password/forgot', { method: 'POST', body: { email } }),
  });
}

/** Password reset or invitation activation: the single-use token goes in the request body. */
export function useTokenPassword(kind: 'reset' | 'activate') {
  const path = kind === 'reset' ? '/auth/password/reset' : '/auth/invitations/accept';
  return useMutation({
    mutationFn: (body: { token: string; password: string }) =>
      apiFetch<AccountMessage>(path, { method: 'POST', body }),
  });
}

/** Reads `token` from the URL fragment (#token=...). Fragments are never sent to servers. */
export function tokenFromHash(hash: string): string {
  return new URLSearchParams(hash.replace(/^#/, '')).get('token') ?? '';
}

export const MIN_PASSWORD = 12;

/** Mirrors the API's domain normalisation ("https://www.Example.com/x" -> "example.com"). */
export function normalizeDomain(value: string): string {
  const host = value.trim().toLowerCase().replace(/^[a-z]+:\/\//, '').split('/')[0] ?? '';
  return (host.split(':')[0] ?? '').replace(/\.$/, '').replace(/^www\./, '');
}
