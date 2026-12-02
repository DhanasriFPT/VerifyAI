import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it } from 'vitest';
import { AppRoutes } from '../../app/App';
import { axeViolations, ME_ANALYST, ME_HR, renderWithProviders, signedInAs } from '../../test/utils';
import type { ActivityItem, CaseDetail } from './api';
import { toTimelineItem } from './presentation';

const OPTIONS = {
  evidence_types: [
    { document_type: 'IDENTITY_DOCUMENT', area: 'IDENTITY', label: 'Identity document' },
    { document_type: 'EXPERIENCE_LETTER', area: 'EMPLOYMENT', label: 'Experience letter' },
    { document_type: 'PAYSLIP', area: 'EMPLOYMENT', label: 'Payslip' },
    { document_type: 'DEGREE_CERTIFICATE', area: 'EDUCATION', label: 'Degree certificate' },
    { document_type: 'UAN_EPFO_EVIDENCE', area: 'UAN', label: 'Candidate-provided UAN/EPFO evidence' },
  ],
  analysts: [{ id: 'an-1', full_name: 'Synthetic Analyst' }],
  hr_recruiters: [{ id: 'u2', full_name: 'Synthetic HR' }],
  email_mode: 'PROVIDER',
  invitation_ttl_hours: 72,
};

const CANDIDATES = {
  items: [
    { id: 'cand-1', candidate_code: 'CAND-00001', full_name: 'Synthetic Ananya Rao', email: 'a@x.example.com', position: 'QA', department: null, location: null, case_count: 0, latest_case_status: null, created_at: '2026-11-18T10:00:00Z' },
  ],
  next_cursor: null,
};

const DETAIL: CaseDetail = {
  id: 'case-1',
  case_reference: 'BGV-2026-00001',
  status: 'DRAFT',
  preliminary_outcome: null,
  candidate_id: 'cand-1',
  candidate_code: 'CAND-00001',
  candidate_name: 'Synthetic Ananya Rao',
  assigned_hr: { id: 'u2', full_name: 'Synthetic HR' },
  assigned_analyst: null,
  due_date: '2026-12-02',
  created_at: '2026-11-18T10:00:00Z',
  status_changed_at: '2026-11-18T10:00:00Z',
  candidate: {
    id: 'cand-1',
    candidate_code: 'CAND-00001',
    full_name: 'Synthetic Ananya Rao',
    email: 'ananya@synthetic-candidate.example.com',
    phone: null,
    position: 'QA Engineer',
    department: null,
    location: null,
    expected_joining_date: null,
  },
  required_evidence: [{ document_type: 'IDENTITY_DOCUMENT', area: 'IDENTITY', label: 'Identity document' }],
  invitation: { state: 'NOT_SENT', sent_at: null, expires_at: null, sent_to: null },
  cancellation_reason: null,
  cancelled_at: null,
  consent: null,
  information_completed_at: null,
  submitted_at: null,
  allowed_actions: ['edit_requirements', 'invite', 'assign', 'cancel'],
  version: 1,
};

const INVITED: CaseDetail = {
  ...DETAIL,
  status: 'INVITED',
  invitation: {
    state: 'SENT',
    sent_at: '2026-11-18T10:05:00Z',
    expires_at: '2026-11-21T10:05:00Z',
    sent_to: DETAIL.candidate.email,
    delivery_status: 'ACCEPTED_BY_PROVIDER',
    delivery_mode: 'PROVIDER',
  },
  allowed_actions: ['resend_invitation', 'assign', 'cancel'],
};

const INVITED_DEV: CaseDetail = {
  ...INVITED,
  invitation: { ...INVITED.invitation, delivery_status: 'CAPTURED_DEV', delivery_mode: 'DEVELOPMENT' },
};

const SEND_FAILED_PROBLEM = {
  status: 502,
  body: {
    type: 'https://verifyai.example/problems/invitation_send_failed',
    title: 'Invitation could not be sent',
    status: 502,
    detail: 'Invitation could not be sent. The email provider did not accept the message.',
  },
};

const ACTIVITY: ActivityItem[] = [
  { id: 'e3', occurred_at: '2026-11-18T10:05:00Z', action: 'case.status_changed', actor_type: 'USER', actor_name: 'Synthetic HR', outcome: 'SUCCESS', details: { from: 'DRAFT', to: 'INVITED' } },
  { id: 'e2', occurred_at: '2026-11-18T10:01:00Z', action: 'case.requirements_set', actor_type: 'USER', actor_name: 'Synthetic HR', outcome: 'SUCCESS', details: { added: ['IDENTITY_DOCUMENT'], removed: [] } },
  { id: 'e1', occurred_at: '2026-11-18T10:00:00Z', action: 'case.created', actor_type: 'USER', actor_name: 'Synthetic HR', outcome: 'SUCCESS', details: { due_date: '2026-12-02' } },
];

const caseRoutes = (detail: CaseDetail = DETAIL) => ({
  '/cases/case-1': { status: 200, body: detail },
  '/cases/case-1/activity': { status: 200, body: ACTIVITY },
  '/cases/options': { status: 200, body: OPTIONS },
});

describe('Create BGV case', () => {
  it('pre-selects the candidate, default evidence and the signed-in HR, then posts the HR flow', async () => {
    const spy = signedInAs(ME_HR, {
      ...caseRoutes(),
      '/candidates': { status: 200, body: CANDIDATES },
      'POST /cases': { status: 201, body: DETAIL },
    });
    renderWithProviders(<AppRoutes />, { route: '/cases/new?candidateId=cand-1' });
    expect(await screen.findByRole('combobox', { name: /^Candidate/ })).toHaveValue('cand-1');
    expect(screen.getByRole('checkbox', { name: 'Identity document' })).toBeChecked();
    expect(screen.getByRole('checkbox', { name: 'Payslip' })).not.toBeChecked();
    expect(screen.getByLabelText(/Assigned HR/)).toHaveValue('u2');

    await userEvent.click(screen.getByRole('checkbox', { name: 'Payslip' }));
    await userEvent.selectOptions(screen.getByLabelText(/Assigned analyst/), 'an-1');
    await userEvent.click(screen.getByRole('button', { name: 'Create case' }));

    expect(await screen.findByRole('heading', { name: 'Synthetic Ananya Rao', level: 1 })).toBeVisible();
    expect(screen.getByText('BGV-2026-00001')).toBeVisible();
    const post = spy.mock.calls.find(([u, init]) => String(u).endsWith('/cases') && init?.method === 'POST');
    const body = JSON.parse(String(post?.[1]?.body));
    expect(body).toMatchObject({ candidate_id: 'cand-1', assigned_analyst_id: 'an-1', assigned_hr_id: 'u2' });
    expect(body.required_evidence).toEqual(['IDENTITY_DOCUMENT', 'EXPERIENCE_LETTER', 'DEGREE_CERTIFICATE', 'PAYSLIP']);
    expect(body.due_date).toMatch(/^\d{4}-\d{2}-\d{2}$/);
  });

  it('requires a candidate and at least one evidence type', async () => {
    const spy = signedInAs(ME_HR, { '/cases/options': { status: 200, body: OPTIONS }, '/candidates': { status: 200, body: CANDIDATES } });
    renderWithProviders(<AppRoutes />, { route: '/cases/new' });
    for (const name of ['Identity document', 'Experience letter', 'Degree certificate']) {
      await userEvent.click(await screen.findByRole('checkbox', { name }));
    }
    await userEvent.click(screen.getByRole('button', { name: 'Create case' }));
    expect(await screen.findByText('Choose the candidate for this case')).toBeVisible();
    expect(screen.getByText('Select at least one type of evidence')).toBeVisible();
    expect(spy.mock.calls.some(([, init]) => init?.method === 'POST')).toBe(false);
  });
});

describe('Case details', () => {
  it('shows case, candidate, evidence, invitation, activity and draft actions', async () => {
    signedInAs(ME_HR, caseRoutes());
    const { container } = renderWithProviders(<AppRoutes />, { route: '/cases/case-1?tab=details' });
    await screen.findByRole('heading', { name: 'Synthetic Ananya Rao', level: 1 });
    expect(screen.getByRole('button', { name: 'Send invitation' })).toBeVisible();
    expect(screen.getByRole('tab', { name: 'Candidate Details' })).toHaveAttribute('aria-selected', 'true');
    expect(await screen.findByRole('heading', { name: 'Case information' })).toBeVisible();
    expect(screen.getByText('Not started')).toBeVisible();
    await userEvent.click(screen.getByRole('button', { name: 'More case actions' }));
    for (const name of ['Edit evidence', 'Reassign', 'Cancel case']) {
      expect(await screen.findByRole('menuitem', { name })).toBeVisible();
    }
    await userEvent.keyboard('{Escape}');
    await userEvent.click(screen.getByRole('tab', { name: 'Activity' }));
    const timeline = await screen.findByRole('list', { name: 'Case activity' });
    expect(within(timeline).getByText('Status changed: Draft → Invited')).toBeVisible();
    expect(within(timeline).getByText('Added: Identity document')).toBeVisible();
    const crumbs = screen.getByRole('navigation', { name: 'Breadcrumb' });
    expect(within(crumbs).getByRole('link', { name: 'BGV Cases' })).toHaveAttribute('href', '/cases');
    expect(within(crumbs).getByText('Case details')).toHaveAttribute('aria-current', 'page');
    expect(await axeViolations(container)).toEqual([]);
  });

  it('confirms success only when the email provider accepted the invitation', async () => {
    const spy = signedInAs(ME_HR, { ...caseRoutes(), 'POST /cases/case-1/invite': { status: 200, body: INVITED } });
    renderWithProviders(<AppRoutes />, { route: '/cases/case-1?tab=details' });
    await userEvent.click(await screen.findByRole('button', { name: 'Send invitation' }));
    expect(await screen.findByText('Invitation sent successfully')).toBeVisible();
    expect(screen.getByText(/accepted the invitation for delivery/)).toBeVisible();
    expect(screen.getByRole('button', { name: 'Resend invitation' })).toBeVisible();
    expect(screen.queryByText(/Email mode: DEVELOPMENT/)).toBeNull();
    expect(spy.mock.calls.some(([u, init]) => String(u).endsWith('/invite') && init?.method === 'POST')).toBe(true);
  });

  it('never reports a development-mailbox capture as delivered', async () => {
    signedInAs(ME_HR, {
      ...caseRoutes(),
      '/cases/options': { status: 200, body: { ...OPTIONS, email_mode: 'DEVELOPMENT' } },
      'POST /cases/case-1/invite': { status: 200, body: INVITED_DEV },
    });
    renderWithProviders(<AppRoutes />, { route: '/cases/case-1?tab=details' });
    expect(await screen.findByText('Email mode: DEVELOPMENT.')).toBeVisible();
    await userEvent.click(await screen.findByRole('button', { name: 'Send invitation' }));
    expect(await screen.findByText('Email mode: DEVELOPMENT')).toBeVisible();
    expect(screen.getByText(/It was not delivered to/)).toBeVisible();
    expect(screen.queryByText('Invitation sent successfully')).toBeNull();
  });

  it('shows the failure with a retry when the provider does not accept the email', async () => {
    let calls = 0;
    const spy = signedInAs(ME_HR, {
      ...caseRoutes(),
      get 'POST /cases/case-1/invite'() {
        calls += 1;
        return calls === 1 ? SEND_FAILED_PROBLEM : { status: 200, body: INVITED };
      },
    });
    renderWithProviders(<AppRoutes />, { route: '/cases/case-1?tab=details' });
    await userEvent.click(await screen.findByRole('button', { name: 'Send invitation' }));
    const alert = await screen.findByRole('alert');
    expect(within(alert).getByText('Invitation could not be sent.')).toBeVisible();
    expect(screen.queryByText('Invitation sent successfully')).toBeNull();
    await userEvent.click(within(alert).getByRole('button', { name: 'Retry Invitation' }));
    expect(await screen.findByText('Invitation sent successfully')).toBeVisible();
    expect(spy.mock.calls.filter(([u, init]) => String(u).endsWith('/invite') && init?.method === 'POST')).toHaveLength(2);
  });

  it('cancel requires a reason and posts it', async () => {
    const spy = signedInAs(ME_HR, {
      ...caseRoutes(),
      'POST /cases/case-1/cancel': {
        status: 200,
        body: { ...DETAIL, status: 'CANCELLED', cancellation_reason: 'Position withdrawn', allowed_actions: [] },
      },
    });
    renderWithProviders(<AppRoutes />, { route: '/cases/case-1?tab=details' });
    await userEvent.click(await screen.findByRole('button', { name: 'More case actions' }));
    await userEvent.click(await screen.findByRole('menuitem', { name: 'Cancel case' }));
    const dialog = await screen.findByRole('dialog', { name: 'Cancel case BGV-2026-00001?' });
    await userEvent.click(within(dialog).getByRole('button', { name: 'Cancel case' }));
    expect(within(dialog).getByText('Give a reason of at least 5 characters')).toBeVisible();
    await userEvent.type(within(dialog).getByLabelText(/Reason/), 'Position withdrawn');
    await userEvent.click(within(dialog).getByRole('button', { name: 'Cancel case' }));
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
    const post = spy.mock.calls.find(([u]) => String(u).endsWith('/cancel'));
    expect(JSON.parse(String(post?.[1]?.body))).toEqual({ reason: 'Position withdrawn' });
    expect(await screen.findByText('Position withdrawn')).toBeVisible();
    expect(screen.queryByRole('button', { name: 'More case actions' })).not.toBeInTheDocument();
  });

  it('analysts see the case read-only', async () => {
    signedInAs(ME_ANALYST, caseRoutes({ ...DETAIL, allowed_actions: [] }));
    renderWithProviders(<AppRoutes />, { route: '/cases/case-1?tab=details' });
    await screen.findByRole('heading', { name: 'Synthetic Ananya Rao', level: 1 });
    expect(screen.queryByRole('button', { name: /invitation|Cancel case|Reassign|Edit evidence|More case actions/ })).not.toBeInTheDocument();
  });
});

describe('Case list', () => {
  it('filters by quick view, outcome and assignment, keeping filters in the URL', async () => {
    const spy = signedInAs(ME_HR, { '/cases': { status: 200, body: { items: [DETAIL], next_cursor: null } } });
    renderWithProviders(<AppRoutes />, { route: '/cases' });
    const table = await screen.findByRole('table', { name: 'BGV cases' });
    expect(within(table).getByRole('link', { name: 'BGV-2026-00001' })).toBeVisible();
    expect(within(table).getByText('HR: Synthetic HR')).toBeVisible();
    const called = (part: string) => spy.mock.calls.some(([u]) => String(u).includes(part));

    await userEvent.click(screen.getByRole('button', { name: 'With candidate' }));
    await waitFor(() => expect(called('status=INVITED&status=CONSENT_PENDING')).toBe(true));
    await userEvent.selectOptions(screen.getByLabelText('Preliminary status'), 'REVIEW_REQUIRED');
    await waitFor(() => expect(called('outcome=REVIEW_REQUIRED')).toBe(true));
    await userEvent.click(screen.getByLabelText('Assigned to me'));
    await waitFor(() => expect(called('assigned_to_me=true')).toBe(true));
  });

  it('opens a specific status from a dashboard link and can clear it', async () => {
    const spy = signedInAs(ME_HR, { '/cases': { status: 200, body: { items: [DETAIL], next_cursor: null } } });
    renderWithProviders(<AppRoutes />, { route: '/cases?status=EXTRACTION_REVIEW' });
    await screen.findByRole('table', { name: 'BGV cases' });
    expect(spy.mock.calls.some(([u]) => String(u).includes('status=EXTRACTION_REVIEW'))).toBe(true);
    await userEvent.click(screen.getByRole('button', { name: /Remove status filter Extraction review/ }));
    await waitFor(() => expect(screen.queryByRole('button', { name: /Remove status filter/ })).toBeNull());
  });
});

describe('toTimelineItem', () => {
  it('maps audit actions to readable titles', () => {
    const base = { id: 'x', occurred_at: '2026-11-18T10:00:00Z', actor_type: 'USER' as const, actor_name: null, outcome: 'SUCCESS' };
    expect(toTimelineItem({ ...base, action: 'case.invitation_sent', details: { resend: true } }).title).toBe('Invitation resent');
    expect(toTimelineItem({ ...base, action: 'case.cancelled', details: { reason: 'Withdrawn' } }).description).toBe('Reason: Withdrawn');
    expect(toTimelineItem({ ...base, action: 'unknown.action', details: {} }).title).toBe('unknown.action');
  });
});

describe('Starting a preliminary BGV case for a Zoho People employee', () => {
  const ZOHO_CANDIDATE = {
    id: 'cand-z',
    candidate_code: 'CAND-00150',
    full_name: 'Synthetic Zoho Employee',
    email: 'synthetic.zoho@example.com',
    phone: null,
    position: 'Software Engineer',
    department: 'Engineering',
    location: null,
    expected_joining_date: null,
    created_at: '2026-11-30T10:00:00Z',
    can_manage: true,
    cases: [] as unknown[],
    external_links: [
      { provider: 'ZOHO_PEOPLE', external_employee_id: 'ZP-1001', link_method: 'CREATED', last_result: 'CREATED', last_synced_at: '2026-11-30T10:00:00Z' },
    ],
  };
  const OPEN_CASE = {
    id: 'case-9',
    case_reference: 'BGV-2026-00009',
    status: 'INVITED',
    preliminary_outcome: null,
    due_date: null,
    created_at: '2026-11-29T10:00:00Z',
    open: true,
  };

  it('uses the standard case form, shows the Zoho source and the candidate even beyond the first 100', async () => {
    const spy = signedInAs(ME_HR, {
      ...caseRoutes(),
      '/candidates': { status: 200, body: CANDIDATES }, // the imported candidate is not in this list
      '/candidates/cand-z': { status: 200, body: ZOHO_CANDIDATE },
      'POST /cases': { status: 201, body: DETAIL },
    });
    const { container } = renderWithProviders(<AppRoutes />, { route: '/cases/new?candidateId=cand-z' });
    expect(await screen.findByText(/Imported from Zoho People \(employee ZP-1001\)/)).toBeVisible();
    expect(screen.getByRole('combobox', { name: /^Candidate/ })).toHaveValue('cand-z');
    expect(screen.getByRole('heading', { name: 'Create BGV case', level: 1 })).toBeVisible();
    expect(await axeViolations(container)).toEqual([]);
    await userEvent.click(screen.getByRole('button', { name: 'Create case' }));
    await waitFor(() => {
      const post = spy.mock.calls.find(([u, init]) => String(u).endsWith('/cases') && init?.method === 'POST');
      expect(JSON.parse(String(post?.[1]?.body))).toMatchObject({ candidate_id: 'cand-z' });
    });
  });

  it('asks HR to confirm before creating a second open case', async () => {
    const spy = signedInAs(ME_HR, {
      ...caseRoutes(),
      '/candidates': { status: 200, body: CANDIDATES },
      '/candidates/cand-z': { status: 200, body: { ...ZOHO_CANDIDATE, cases: [OPEN_CASE] } },
      'POST /cases': { status: 201, body: DETAIL },
    });
    renderWithProviders(<AppRoutes />, { route: '/cases/new?candidateId=cand-z' });
    expect(await screen.findByText(/already has an open preliminary BGV case/)).toBeVisible();
    expect(screen.getByRole('link', { name: 'BGV-2026-00009' })).toHaveAttribute('href', '/cases/case-9');
    await userEvent.click(screen.getByRole('button', { name: 'Create case' }));
    expect(await screen.findByText(/Confirm below to create another one/)).toBeVisible();
    expect(spy.mock.calls.some(([u, init]) => String(u).endsWith('/cases') && init?.method === 'POST')).toBe(false);

    await userEvent.click(screen.getByRole('checkbox', { name: 'Create another case for this candidate' }));
    await userEvent.click(screen.getByRole('button', { name: 'Create case' }));
    await waitFor(() => expect(spy.mock.calls.some(([u, init]) => String(u).endsWith('/cases') && init?.method === 'POST')).toBe(true));
  });

  it('shows the Zoho employee ID on the case', async () => {
    signedInAs(ME_HR, caseRoutes({ ...DETAIL, candidate: { ...DETAIL.candidate, zoho_employee_id: 'ZP-1001' } }));
    renderWithProviders(<AppRoutes />, { route: '/cases/case-1?tab=details' });
    expect(await screen.findByText('Zoho People employee')).toBeVisible();
    expect(screen.getByText('ZP-1001')).toBeVisible();
  });
});
