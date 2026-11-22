import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { AppRoutes } from '../../../app/App';
import { axeViolations, ME_ANALYST, ME_HR, mockFetch, renderWithProviders, signedInAs } from '../../../test/utils';
import type { CaseDetail } from '../api';
import type { InvitationLink } from './CandidateLinkCard';

const URL = 'http://localhost:3000/candidate/invite/tok_SyntheticOpaqueToken_0123456789abcdefABCDEF';

const CASE: CaseDetail = {
  id: 'c1',
  case_reference: 'BGV-2026-00200',
  status: 'DRAFT',
  preliminary_outcome: null,
  candidate_id: 'cand-1',
  candidate_code: 'CAND-00200',
  candidate_name: 'Synthetic Link Candidate',
  assigned_hr: { id: 'u2', full_name: 'Synthetic HR' },
  assigned_analyst: null,
  due_date: '2026-12-02',
  created_at: '2026-11-20T10:00:00Z',
  status_changed_at: '2026-11-20T10:00:00Z',
  candidate: {
    id: 'cand-1', candidate_code: 'CAND-00200', full_name: 'Synthetic Link Candidate', email: 'link@synthetic-candidate.example.com',
    phone: null, position: null, department: null, location: null, expected_joining_date: null,
  },
  required_evidence: [{ document_type: 'EXPERIENCE_LETTER', area: 'EMPLOYMENT', label: 'Experience letter' }],
  invitation: { state: 'NOT_SENT', sent_at: null, expires_at: null, sent_to: null },
  cancellation_reason: null,
  cancelled_at: null,
  consent: null,
  information_completed_at: null,
  submitted_at: null,
  allowed_actions: ['invite', 'assign', 'cancel'],
  version: 1,
};

function link(over: Partial<InvitationLink> = {}): InvitationLink {
  return {
    case_id: 'c1', status: 'NONE', channel: null, invitation_url: null, created_at: null, created_by_name: null,
    expires_at: null, used_at: null, revoked_at: null, expiry_hours: 168, can_manage: true, can_generate: true, ...over,
  };
}

const ACTIVE = link({
  status: 'ACTIVE', channel: 'MANUAL', invitation_url: URL, created_at: '2026-11-20T10:01:00Z',
  created_by_name: 'Synthetic HR', expires_at: '2026-11-27T10:01:00Z',
});

const BASE = {
  '/cases/c1': { status: 200, body: CASE },
  '/cases/c1/activity': { status: 200, body: [] },
  '/cases/options': { status: 200, body: { email_mode: 'DEVELOPMENT', invitation_ttl_hours: 168, evidence_types: [], analysts: [], hr_recruiters: [] } },
};

afterEach(() => vi.restoreAllMocks());

describe('Generate Candidate Link (HR)', () => {
  it('generates a link, shows it with its expiry, and copies the full URL', async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, 'clipboard', { value: { writeText }, configurable: true });
    const spy = signedInAs(ME_HR, {
      ...BASE,
      'GET /cases/c1/invitation-link': { status: 200, body: link() },
      'POST /cases/c1/invitation-link': { status: 200, body: ACTIVE },
    });
    const { container } = renderWithProviders(<AppRoutes />, { route: '/cases/c1?tab=details' });
    const card = (await screen.findByRole('heading', { name: 'Candidate invitation link' })).closest('section') as HTMLElement;
    expect(await within(card).findByText('No link generated')).toBeVisible();

    await userEvent.click(within(card).getByRole('button', { name: 'Generate Candidate Link' }));
    const input = await within(card).findByLabelText('Candidate Invitation Link');
    expect(input).toHaveValue(URL);
    expect(within(card).getByText('Share this secure link with the candidate. The link expires in 7 days.')).toBeVisible();
    expect(within(card).getByRole('button', { name: 'Regenerate Link' })).toBeVisible();
    expect(within(card).getByRole('button', { name: 'Revoke Link' })).toBeVisible();
    expect(spy.mock.calls.some(([u, i]) => String(u).endsWith('/cases/c1/invitation-link') && i?.method === 'POST')).toBe(true);

    await userEvent.click(within(card).getByRole('button', { name: 'Copy Link' }));
    expect(writeText).toHaveBeenCalledWith(URL);
    expect(await within(card).findByText('Link copied')).toBeVisible();
    expect(await axeViolations(container)).toEqual([]);
  });

  it('shows the existing active link and asks before revoking it', async () => {
    const spy = signedInAs(ME_HR, {
      ...BASE,
      'GET /cases/c1/invitation-link': { status: 200, body: ACTIVE },
      'POST /cases/c1/invitation-link/revoke': {
        status: 200,
        body: link({ status: 'REVOKED', channel: 'MANUAL', revoked_at: '2026-11-20T11:00:00Z', expires_at: ACTIVE.expires_at }),
      },
    });
    renderWithProviders(<AppRoutes />, { route: '/cases/c1?tab=details' });
    expect(await screen.findByLabelText('Candidate Invitation Link')).toHaveValue(URL);
    expect(screen.queryByRole('button', { name: 'Generate Candidate Link' })).toBeNull();

    await userEvent.click(screen.getByRole('button', { name: 'Revoke Link' }));
    const dialog = await screen.findByRole('dialog', { name: 'Revoke candidate link?' });
    await userEvent.click(within(dialog).getByRole('button', { name: 'Revoke Link' }));
    await waitFor(() => expect(screen.getByText('Revoked', { selector: 'span' })).toBeVisible());
    expect(screen.queryByLabelText('Candidate Invitation Link')).toBeNull();
    expect(spy.mock.calls.some(([u]) => String(u).endsWith('/invitation-link/revoke'))).toBe(true);
  });

  it('is not shown to roles that cannot manage the case', async () => {
    signedInAs(ME_ANALYST, { ...BASE, 'GET /cases/c1/invitation-link': { status: 403, body: { status: 403, title: 'Forbidden' } } });
    renderWithProviders(<AppRoutes />, { route: '/cases/c1?tab=details' });
    await screen.findByRole('heading', { name: 'Case information' });
    expect(screen.queryByRole('heading', { name: 'Candidate invitation link' })).toBeNull();
  });
});

describe('Candidate opens a shared link', () => {
  const TOKEN = 'tok_SyntheticOpaqueToken_0123456789abcdefABCDEF';

  function candidate(status: Record<string, unknown>, accept?: { status: number; body?: unknown }) {
    return mockFetch((url, init) => {
      const path = url.replace('/api/v1', '').split('?')[0] ?? '';
      const method = (init.method ?? 'GET').toUpperCase();
      if (method === 'POST' && path === '/candidate/invitations/status') {
        expect(JSON.parse(String(init.body))).toEqual({ token: TOKEN }); // token in the body only
        return { status: 200, body: status };
      }
      if (method === 'POST' && path === '/candidate/invitations/accept' && accept) return accept;
      if (path === '/candidate/me') return { status: 401, body: { status: 401, title: 'Unauthorized' } };
      return { status: 404, body: { status: 404, title: 'Not found' } };
    });
  }

  it('shows the welcome page for a valid link and continues only when asked', async () => {
    const spy = candidate(
      { state: 'VALID', message: null, organization_name: 'Demo Tenant (Synthetic)', expires_at: '2026-11-27T10:00:00Z' },
      { status: 410, body: { status: 410, title: 'Gone', detail: 'This invitation link is no longer active. Please contact the HR/BGV team.' } },
    );
    renderWithProviders(<AppRoutes />, { route: `/candidate/invite/${TOKEN}` });
    expect(await screen.findByRole('heading', { name: 'Background Verification' })).toBeVisible();
    expect(screen.getByText(/You have been invited to provide information and documents for preliminary background verification/)).toBeVisible();
    expect(spy.mock.calls.some(([u]) => String(u).includes('/invitations/accept'))).toBe(false); // not used yet
    await userEvent.click(screen.getByRole('button', { name: 'Continue' }));
    expect(await screen.findByText('This invitation link is no longer active. Please contact the HR/BGV team.')).toBeVisible();
    expect(spy.mock.calls.every(([u]) => !String(u).includes(TOKEN))).toBe(true); // never in an API URL
  });

  it.each([
    ['INVALID', 'This invitation link is invalid.'],
    ['EXPIRED', 'This invitation link has expired. Please contact the HR/BGV team for a new invitation.'],
    ['REVOKED', 'This invitation link is no longer active. Please contact the HR/BGV team.'],
    ['ALREADY_SUBMITTED', 'This background verification information has already been submitted.'],
  ])('%s link shows its message and no Continue button', async (state, message) => {
    candidate({ state, message, organization_name: null, expires_at: null });
    renderWithProviders(<AppRoutes />, { route: `/candidate/invite/${TOKEN}` });
    expect(await screen.findByText(message)).toBeVisible();
    expect(screen.queryByRole('button', { name: 'Continue' })).toBeNull();
  });
});
