import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it } from 'vitest';
import { AppRoutes } from '../../app/App';
import { apiFetch } from '../../lib/api';
import { axeViolations, ME_ANALYST, ME_HR, mockFetch, renderWithProviders, signedInAs } from '../../test/utils';
import type { Overview } from './api';

const TOKEN = 'tok_SyntheticInvitationToken_0123456789abcdef';

function overview(overrides: Partial<Overview> = {}): Overview {
  return {
    case_reference: 'BGV-2026-00007',
    organization_name: 'Demo Tenant (Synthetic)',
    candidate_name: 'Synthetic Candidate',
    candidate_email: 'cand@synthetic-candidate.example.com',
    status: 'CONSENT_PENDING',
    stage: 'CONSENT',
    can_edit: false,
    consent: null,
    current_notice_version: '2026-11.1',
    profile_complete: false,
    employment_count: 0,
    education_count: 0,
    requires_employment: true,
    requires_education: true,
    information_completed_at: null,
    submitted_at: null,
    checklist: [
      { document_type: 'IDENTITY_DOCUMENT', area: 'IDENTITY', label: 'Identity document', required: true, uploaded_count: 0 },
      { document_type: 'PAYSLIP', area: 'EMPLOYMENT', label: 'Payslip', required: false, uploaded_count: 0 },
    ],
    max_upload_bytes: 10 * 1024 * 1024,
    ...overrides,
  };
}

const NOTICE = {
  version: '2026-11.1',
  purpose: 'PRELIMINARY_BACKGROUND_VERIFICATION',
  purpose_label: 'Preliminary background verification',
  title: 'Consent for preliminary background verification',
  organization_name: 'Demo Tenant (Synthetic)',
  sections: [
    { heading: 'Why we are asking', body: 'Synthetic notice body.' },
    { heading: 'What we will never ask for', body: 'We will never ask for passwords or OTPs.' },
  ],
  acknowledgement: 'I have read this notice and I consent.',
};

const CONSENT = { state: 'GIVEN' as const, notice_version: '2026-11.1', purpose: NOTICE.purpose, given_at: '2026-11-18T10:00:00Z', withdrawn_at: null };

type Route = { status: number; body?: unknown };
function candidateApi(routes: Record<string, Route | (() => Route)>) {
  return mockFetch((url, init) => {
    const path = url.replace('/api/v1', '').split('?')[0] ?? '';
    const method = (init.method ?? 'GET').toUpperCase();
    const r = routes[`${method} ${path}`] ?? routes[path];
    if (r) return typeof r === 'function' ? r() : r;
    return { status: 404, body: { status: 404, title: 'Not found' } };
  });
}

beforeEach(() => {
  document.cookie = 'verifyai_candidate_csrf=cand-csrf-1; path=/';
  document.cookie = 'verifyai_csrf=staff-csrf-1; path=/';
});

describe('Invitation link', () => {
  it('sends the token in the request body and opens the consent step', async () => {
    const spy = candidateApi({
      'POST /candidate/invitations/accept': { status: 200, body: overview() },
      '/candidate/me': { status: 200, body: overview() },
      '/candidate/consent/notice': { status: 200, body: NOTICE },
    });
    renderWithProviders(<AppRoutes />, { route: `/candidate/invitation/${TOKEN}` });
    expect(await screen.findByRole('heading', { name: NOTICE.title })).toBeInTheDocument();
    const accept = spy.mock.calls.find(([u]) => String(u).endsWith('/invitations/accept'));
    expect(accept?.[0]).toBe('/api/v1/candidate/invitations/accept');
    expect(JSON.parse(String(accept?.[1]?.body))).toEqual({ token: TOKEN });
    // The token never appears in any API URL.
    expect(spy.mock.calls.every(([u]) => !String(u).includes(TOKEN))).toBe(true);
  });

  it('explains when a link has already been used', async () => {
    candidateApi({
      'POST /candidate/invitations/accept': {
        status: 410,
        body: { status: 410, title: 'Invitation link unavailable', detail: 'This link has already been used.', reason: 'already_used' },
      },
      '/candidate/me': { status: 401, body: { status: 401, title: 'Authentication required' } },
    });
    renderWithProviders(<AppRoutes />, { route: `/candidate/invitation/${TOKEN}` });
    expect(await screen.findByText('This link has already been used.')).toBeInTheDocument();
    expect(screen.getByText('This link cannot be used')).toBeInTheDocument();
  });
});

describe('Consent', () => {
  it('requires the acknowledgement and records consent for the shown notice version', async () => {
    let consented = false;
    const spy = candidateApi({
      '/candidate/me': () => ({
        status: 200,
        body: consented ? overview({ stage: 'INFORMATION', status: 'INFORMATION_PENDING', consent: CONSENT, can_edit: true }) : overview(),
      }),
      '/candidate/consent/notice': { status: 200, body: NOTICE },
      'POST /candidate/consent': () => {
        consented = true;
        return { status: 201, body: CONSENT };
      },
      '/candidate/profile': { status: 200, body: null },
    });
    const { container } = renderWithProviders(<AppRoutes />, { route: '/candidate' });
    await screen.findByRole('heading', { name: NOTICE.title });
    expect(await axeViolations(container)).toEqual([]);

    await userEvent.click(screen.getByRole('button', { name: 'I consent' }));
    expect(await screen.findByText('Tick the box to confirm you consent')).toBeInTheDocument();
    expect(spy.mock.calls.some(([u]) => String(u).endsWith('/candidate/consent'))).toBe(false);

    await userEvent.click(screen.getByRole('checkbox', { name: NOTICE.acknowledgement }));
    await userEvent.click(screen.getByRole('button', { name: 'I consent' }));
    expect(await screen.findByRole('heading', { name: 'Personal information' })).toBeInTheDocument();
    const call = spy.mock.calls.find(([u, i]) => String(u).endsWith('/candidate/consent') && i?.method === 'POST');
    expect(JSON.parse(String(call?.[1]?.body))).toEqual({ notice_version: '2026-11.1', purpose: NOTICE.purpose, accepted: true });
    // Candidate requests carry the candidate CSRF token, never the staff one.
    expect((call?.[1]?.headers as Record<string, string>)['X-CSRF-Token']).toBe('cand-csrf-1');
  });
});

describe('Information', () => {
  it('warns against sharing credentials and never sends a blank UAN', async () => {
    const spy = candidateApi({
      '/candidate/me': { status: 200, body: overview({ stage: 'INFORMATION', status: 'INFORMATION_PENDING', consent: CONSENT, can_edit: true }) },
      '/candidate/profile': { status: 200, body: null },
      'PUT /candidate/profile': { status: 200, body: {} },
      '/candidate/employments': { status: 200, body: [] },
    });
    const { container } = renderWithProviders(<AppRoutes />, { route: '/candidate' });
    const form = await screen.findByRole('form', { name: 'Personal information' });
    expect(screen.getByText('Never share passwords or OTPs')).toBeInTheDocument();
    expect(screen.getByText(/never your UAN\/EPFO password or OTP/)).toBeInTheDocument();
    expect(await axeViolations(container)).toEqual([]);

    await userEvent.type(within(form).getByLabelText(/Full name/), 'Synthetic Candidate');
    await userEvent.type(within(form).getByLabelText(/Date of birth/), '1995-04-12');
    await userEvent.type(within(form).getByLabelText(/Phone/), '+91 90000 00000');
    await userEvent.type(within(form).getByLabelText(/Address line 1/), '1 Example Street');
    await userEvent.type(within(form).getByLabelText(/^City/), 'Bengaluru');
    await userEvent.type(within(form).getByLabelText(/^State/), 'Karnataka');
    await userEvent.type(within(form).getByLabelText(/Postal code/), '560001');
    await userEvent.click(within(form).getByRole('button', { name: 'Save and continue' }));

    await waitFor(() => expect(spy.mock.calls.some(([, i]) => i?.method === 'PUT')).toBe(true));
    const put = spy.mock.calls.find(([, i]) => i?.method === 'PUT');
    const body = JSON.parse(String(put?.[1]?.body));
    expect(body).not.toHaveProperty('uan');
    expect(Object.keys(body).some((k) => /password|otp|pin/i.test(k))).toBe(false);
    expect(await screen.findByRole('heading', { name: 'Employment history' })).toBeInTheDocument();
  });
});

describe('Status views', () => {
  it('shows the submitted confirmation without any decision language', async () => {
    candidateApi({
      '/candidate/me': {
        status: 200,
        body: overview({ stage: 'SUBMITTED', status: 'AI_PROCESSING', consent: CONSENT, submitted_at: '2026-11-18T12:00:00Z' }),
      },
    });
    renderWithProviders(<AppRoutes />, { route: '/candidate' });
    expect(await screen.findByText(/your information has been submitted/)).toBeInTheDocument();
    expect(screen.getByText(/This is not a hiring decision/)).toBeInTheDocument();
    expect(document.body.textContent).not.toMatch(/\b(passed|failed|rejected|fraud)\b/i);
    expect(screen.getByRole('button', { name: 'Withdraw consent' })).toBeInTheDocument();
  });

  it('shows a clarification request, accepts additional evidence and a response', async () => {
    const open = {
      id: 'q1', message: 'Please explain the designation shown on your experience letter.', created_at: '2026-11-19T10:00:00Z',
      status: 'OPEN', response_text: null, responded_at: null, attachments: [], can_respond: true,
    };
    const spy = candidateApi({
      '/candidate/me': { status: 200, body: overview({ stage: 'CLARIFICATION', status: 'CLARIFICATION_REQUIRED', consent: CONSENT }) },
      '/candidate/clarifications': { status: 200, body: [open] },
      'POST /candidate/clarifications/documents': { status: 201, body: [open] },
      'POST /candidate/clarifications/response': { status: 200, body: [{ ...open, status: 'RESPONDED', can_respond: false, response_text: 'My title changed in 2021.' }] },
    });
    renderWithProviders(<AppRoutes />, { route: '/candidate' });
    expect(await screen.findByText(open.message)).toBeInTheDocument();
    expect(screen.getByText(/routine part of the review and is not a decision/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Add a document' })).toBeDisabled(); // choose a type first
    await userEvent.selectOptions(screen.getByLabelText(/Document type/), 'RELIEVING_LETTER');
    const input = document.querySelector('input[data-upload-for="Add a document"]') as HTMLInputElement;
    await userEvent.upload(input, new File(['%PDF-1.4'], 'relieving.pdf', { type: 'application/pdf' }));
    await waitFor(() => expect(spy.mock.calls.some(([u]) => String(u).endsWith('/clarifications/documents'))).toBe(true));
    const form = spy.mock.calls.find(([u]) => String(u).endsWith('/clarifications/documents'))?.[1]?.body as FormData;
    expect(form.get('document_type')).toBe('RELIEVING_LETTER');

    await userEvent.click(screen.getByRole('button', { name: 'Send response' }));
    expect(screen.getByText('Enter your response.')).toBeInTheDocument();
    await userEvent.type(screen.getByLabelText(/^Response/), 'My title changed in 2021.');
    await userEvent.click(screen.getByRole('button', { name: 'Send response' }));
    await waitFor(() => expect(spy.mock.calls.some(([u]) => String(u).endsWith('/clarifications/response'))).toBe(true));
    expect(document.body.textContent).not.toMatch(/\b(passed|failed|rejected|fraud|discrepanc)/i);
  });

  it('explains a withdrawn consent and offers to consent again while collecting', async () => {
    candidateApi({
      '/candidate/me': {
        status: 200,
        body: overview({ stage: 'CONSENT_WITHDRAWN', status: 'DOCUMENTS_PENDING', consent: { ...CONSENT, state: 'WITHDRAWN', withdrawn_at: '2026-11-18T11:00:00Z' } }),
      },
      '/candidate/consent/notice': { status: 200, body: NOTICE },
    });
    renderWithProviders(<AppRoutes />, { route: '/candidate' });
    expect(await screen.findByText('You have withdrawn your consent')).toBeInTheDocument();
    expect(await screen.findByText(/You withdrew your consent earlier/)).toBeInTheDocument();
  });

  it('shows a session-ended page without a candidate session', async () => {
    candidateApi({ '/candidate/me': { status: 401, body: { status: 401, title: 'Authentication required' } } });
    renderWithProviders(<AppRoutes />, { route: '/candidate' });
    expect(await screen.findByRole('heading', { name: 'Your session has ended' })).toBeInTheDocument();
  });
});

describe('apiFetch multipart', () => {
  it('sends FormData as-is with the chosen CSRF cookie', async () => {
    const spy = mockFetch(() => ({ status: 201, body: {} }));
    const form = new FormData();
    form.append('document_type', 'RESUME');
    await apiFetch('/candidate/documents', { method: 'POST', body: form, csrfCookie: 'verifyai_candidate_csrf' });
    const init = spy.mock.calls[0]?.[1];
    expect(init?.body).toBe(form);
    expect((init?.headers as Record<string, string>)['Content-Type']).toBeUndefined();
    expect((init?.headers as Record<string, string>)['X-CSRF-Token']).toBe('cand-csrf-1');
  });
});

const CASE = {
  id: 'case-1',
  case_reference: 'BGV-2026-00007',
  status: 'AI_PROCESSING',
  preliminary_outcome: null,
  candidate_id: 'cand-1',
  candidate_code: 'CAND-00001',
  candidate_name: 'Synthetic Candidate',
  assigned_hr: { id: 'u2', full_name: 'Synthetic HR' },
  assigned_analyst: null,
  due_date: '2026-12-02',
  created_at: '2026-11-18T10:00:00Z',
  status_changed_at: '2026-11-18T10:00:00Z',
  candidate: {
    id: 'cand-1', candidate_code: 'CAND-00001', full_name: 'Synthetic Candidate', email: 'c@synthetic-candidate.example.com',
    phone: null, position: null, department: null, location: null, expected_joining_date: null,
  },
  required_evidence: [{ document_type: 'IDENTITY_DOCUMENT', area: 'IDENTITY', label: 'Identity document' }],
  invitation: { state: 'ACCEPTED', sent_at: '2026-11-18T10:00:00Z', expires_at: '2026-11-25T10:00:00Z', sent_to: 'c@synthetic-candidate.example.com' },
  cancellation_reason: null,
  cancelled_at: null,
  consent: CONSENT,
  information_completed_at: '2026-11-18T11:00:00Z',
  submitted_at: '2026-11-18T12:00:00Z',
  allowed_actions: ['assign', 'cancel'],
  version: 3,
};
const VERSION = {
  id: 'ver-1', version_no: 2, original_filename: 'id-card.pdf', content_type: 'application/pdf', size_bytes: 2048,
  sha256: 'a'.repeat(64), scan_status: 'CLEAN', uploaded_at: '2026-11-18T11:30:00Z', uploaded_by_type: 'CANDIDATE',
};
const DOCS = [{
  id: 'doc-1', document_type: 'IDENTITY_DOCUMENT', area: 'IDENTITY', label: 'Identity document', employment_id: null,
  education_id: null, created_at: '2026-11-18T11:00:00Z', removed_at: null, current_version: VERSION, versions: [VERSION],
}];
const SUBMISSION = {
  consent_history: [CONSENT],
  profile: {
    full_name: 'Synthetic Candidate', other_names: null, date_of_birth: '1995-04-12', phone: '+91 90000 00000',
    address_line1: '1 Example Street', address_line2: null, city: 'Bengaluru', state: 'Karnataka', postal_code: '560001',
    country: 'India', uan_masked: 'XXXXXXXX0400', updated_at: '2026-11-18T11:00:00Z',
  },
  employments: [], educations: [], information_completed_at: '2026-11-18T11:00:00Z', submitted_at: '2026-11-18T12:00:00Z',
};
const staffRoutes = {
  '/cases/case-1': { status: 200, body: CASE },
  '/cases/case-1/activity': { status: 200, body: [] },
  '/cases/case-1/documents': { status: 200, body: DOCS },
  '/cases/case-1/submission': { status: 200, body: SUBMISSION },
};

describe('Staff case page', () => {
  it('shows consent, documents with download links and masked UAN to analysts', async () => {
    signedInAs(ME_ANALYST, staffRoutes);
    renderWithProviders(<AppRoutes />, { route: '/cases/case-1?tab=details' });
    expect(await screen.findByText('Consent given')).toBeInTheDocument();
    expect(await screen.findByText('XXXXXXXX0400')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('tab', { name: /Documents/ }));
    const docs = await screen.findByRole('list', { name: 'Candidate documents' });
    expect(within(docs).getByRole('button', { name: 'Preview Identity document' })).toBeVisible();
    await userEvent.click(within(docs).getByRole('button', { name: 'Version history for Identity document' }));
    const drawer = await screen.findByRole('dialog', { name: 'History: Identity document' });
    const link = within(drawer).getByRole('link', { name: /Download version 2/ });
    expect(link).toHaveAttribute('href', '/api/v1/cases/case-1/documents/doc-1/versions/ver-1/content');
  });

  it('shows HR the document list without file access or personal details', async () => {
    const spy = signedInAs(ME_HR, staffRoutes);
    renderWithProviders(<AppRoutes />, { route: '/cases/case-1?tab=documents' });
    const docs = await screen.findByRole('list', { name: 'Candidate documents' });
    expect(within(docs).getAllByText(/Identity document/).length).toBeGreaterThan(0);
    expect(within(docs).queryByRole('link')).toBeNull();
    expect(within(docs).queryByRole('button', { name: /Preview/ })).toBeNull();
    expect(screen.queryByText('Candidate-provided information')).toBeNull();
    expect(spy.mock.calls.some(([u]) => String(u).endsWith('/submission'))).toBe(false);
  });
});

describe('Details on file (Zoho People)', { timeout: 30000 }, () => {
  const ON_FILE = {
    full_name: 'Synthetic Employee 1',
    email: 'synthetic.employee1@example.com',
    phone: '+91 90000 10001',
    position: 'Software Engineer',
    department: 'Engineering',
    location: null,
    expected_joining_date: '2021-01-15',
    source: 'HR_SYSTEM' as const,
    source_name: 'Zoho People',
  };
  const collecting = (extra: Partial<Overview> = {}) =>
    overview({ stage: 'INFORMATION', status: 'INFORMATION_PENDING', consent: CONSENT, can_edit: true, record_on_file: ON_FILE, ...extra });

  it('shows what HR holds, pre-fills the form and lets the candidate confirm', async () => {
    const spy = candidateApi({
      '/candidate/me': { status: 200, body: collecting() },
      '/candidate/profile': { status: 200, body: null },
      'POST /candidate/record-review': { status: 200, body: collecting({ record_review: { confirmed: true, note: null, reviewed_at: '2026-11-30T10:00:00Z' } }) },
    });
    const { container } = renderWithProviders(<AppRoutes />, { route: '/candidate' });
    expect(await screen.findByRole('heading', { name: 'Details your employer has on file' })).toBeVisible();
    expect(screen.getByText(/HR system \(Zoho People\)/)).toBeVisible();
    expect(screen.getByText('Software Engineer')).toBeVisible();
    const form = screen.getByRole('form', { name: 'Personal information' });
    expect(within(form).getByLabelText(/Full name/)).toHaveValue('Synthetic Employee 1');
    expect(within(form).getByLabelText(/Phone/)).toHaveValue('+91 90000 10001');
    expect(container.textContent).not.toMatch(/ZP-\d+/); // the Zoho employee ID is not shown
    expect(await axeViolations(container)).toEqual([]);

    await userEvent.click(screen.getByRole('button', { name: 'These details are correct' }));
    await waitFor(() => {
      const post = spy.mock.calls.find(([u, i]) => String(u).endsWith('/record-review') && i?.method === 'POST');
      expect(JSON.parse(String(post?.[1]?.body))).toEqual({ confirmed: true });
    });
  });

  it('sends a correction note to HR', async () => {
    const spy = candidateApi({
      '/candidate/me': { status: 200, body: collecting() },
      '/candidate/profile': { status: 200, body: null },
      'POST /candidate/record-review': { status: 200, body: collecting() },
    });
    renderWithProviders(<AppRoutes />, { route: '/candidate' });
    await userEvent.click(await screen.findByRole('button', { name: 'Something is wrong' }));
    const form = screen.getByRole('form', { name: 'Tell HR what is wrong' });
    expect(within(form).getByRole('button', { name: 'Send to HR' })).toBeDisabled();
    await userEvent.type(within(form).getByLabelText(/What is wrong/), 'Department should be Quality Engineering');
    await userEvent.click(within(form).getByRole('button', { name: 'Send to HR' }));
    await waitFor(() => {
      const post = spy.mock.calls.find(([u, i]) => String(u).endsWith('/record-review') && i?.method === 'POST');
      expect(JSON.parse(String(post?.[1]?.body))).toEqual({ confirmed: false, note: 'Department should be Quality Engineering' });
    });
  });

  it('shows staff the candidate’s correction request', async () => {
    signedInAs(ME_ANALYST, {
      ...staffRoutes,
      '/cases/case-1/submission': {
        status: 200,
        body: { ...SUBMISSION, record_review: { confirmed: false, note: 'Department should be Quality Engineering', reviewed_at: '2026-11-30T10:00:00Z' } },
      },
    });
    renderWithProviders(<AppRoutes />, { route: '/cases/case-1?tab=details' });
    expect(await screen.findByText(/The candidate says the details HR has on file need correcting/)).toBeVisible();
    expect(screen.getByText(/Department should be Quality Engineering/)).toBeVisible();
  });
});
