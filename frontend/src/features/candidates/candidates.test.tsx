import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it } from 'vitest';
import { AppRoutes } from '../../app/App';
import { axeViolations, ME_ANALYST, ME_HR, renderWithProviders, signedInAs } from '../../test/utils';

const CANDIDATE = {
  id: 'cand-1',
  candidate_code: 'CAND-00001',
  full_name: 'Synthetic Ananya Rao',
  email: 'ananya@synthetic-candidate.example.com',
  phone: '+91 98765 43210',
  position: 'QA Engineer',
  department: 'Quality',
  location: 'Bengaluru',
  expected_joining_date: '2027-01-15',
  created_at: '2026-11-18T10:00:00Z',
};

const LIST = {
  items: [{ ...CANDIDATE, case_count: 1, latest_case_status: 'INVITED' }],
  next_cursor: null,
};

const DETAIL = {
  ...CANDIDATE,
  can_manage: true,
  cases: [
    {
      id: 'case-1',
      case_reference: 'BGV-2026-00001',
      status: 'INVITED',
      preliminary_outcome: null,
      due_date: '2026-12-02',
      created_at: '2026-11-18T10:00:00Z',
    },
  ],
};

describe('Candidate list', () => {
  it('lists candidates with ID, latest case status and a link to details', async () => {
    signedInAs(ME_HR, { '/candidates': { status: 200, body: LIST } });
    renderWithProviders(<AppRoutes />, { route: '/candidates' });
    const table = await screen.findByRole('table', { name: 'Candidates' });
    expect(within(table).getByText('CAND-00001')).toBeVisible();
    expect(within(table).getByText('Invited')).toBeVisible();
    expect(within(table).getByRole('link', { name: 'Synthetic Ananya Rao' })).toHaveAttribute('href', '/candidates/cand-1');
    expect(screen.getByRole('link', { name: 'Create candidate' })).toBeVisible();
  });

  it('searches by query', async () => {
    const spy = signedInAs(ME_HR, { '/candidates': { status: 200, body: LIST } });
    renderWithProviders(<AppRoutes />, { route: '/candidates' });
    await userEvent.type(await screen.findByLabelText('Search candidates'), 'ananya');
    await userEvent.click(screen.getByRole('button', { name: 'Search' }));
    await waitFor(() => expect(spy.mock.calls.some(([u]) => String(u).includes('q=ananya'))).toBe(true));
  });

  it('analysts can browse but not create candidates', async () => {
    signedInAs(ME_ANALYST, { '/candidates': { status: 200, body: LIST } });
    renderWithProviders(<AppRoutes />, { route: '/candidates' });
    await screen.findByRole('table', { name: 'Candidates' });
    expect(screen.queryByRole('link', { name: 'Create candidate' })).not.toBeInTheDocument();
  });
});

describe('Create candidate', () => {
  it('validates required fields and phone format before submitting', async () => {
    const spy = signedInAs(ME_HR);
    renderWithProviders(<AppRoutes />, { route: '/candidates/new' });
    await userEvent.type(await screen.findByLabelText(/Phone/), '12');
    await userEvent.click(screen.getByRole('button', { name: 'Create candidate' }));
    expect(await screen.findByText('Enter the candidate name')).toBeVisible();
    expect(screen.getByText('Enter an email address')).toBeVisible();
    expect(screen.getByText('Enter the position')).toBeVisible();
    expect(screen.getByText('Enter 7-15 digits, optionally starting with +')).toBeVisible();
    expect(spy.mock.calls.some(([, init]) => init?.method === 'POST')).toBe(false);
  });

  it('creates the candidate and opens their details', async () => {
    const spy = signedInAs(ME_HR, {
      'POST /candidates': { status: 201, body: CANDIDATE },
      '/candidates/cand-1': { status: 200, body: DETAIL },
    });
    renderWithProviders(<AppRoutes />, { route: '/candidates/new' });
    await userEvent.type(await screen.findByLabelText(/Full name/), 'Synthetic Ananya Rao');
    await userEvent.type(screen.getByLabelText(/^Email/), 'ananya@synthetic-candidate.example.com');
    await userEvent.type(screen.getByLabelText(/Position/), 'QA Engineer');
    await userEvent.click(screen.getByRole('button', { name: 'Create candidate' }));
    expect(await screen.findByRole('heading', { name: 'Synthetic Ananya Rao', level: 1 })).toBeVisible();
    const post = spy.mock.calls.find(([, init]) => init?.method === 'POST');
    expect(JSON.parse(String(post?.[1]?.body))).toEqual({
      full_name: 'Synthetic Ananya Rao',
      email: 'ananya@synthetic-candidate.example.com',
      phone: null,
      position: 'QA Engineer',
      department: null,
      location: null,
      expected_joining_date: null,
    });
  });

  it('shows a server conflict', async () => {
    signedInAs(ME_HR, {
      'POST /candidates': { status: 409, body: { status: 409, title: 'Conflict', detail: 'A candidate with this email already exists' } },
    });
    renderWithProviders(<AppRoutes />, { route: '/candidates/new' });
    await userEvent.type(await screen.findByLabelText(/Full name/), 'X Y');
    await userEvent.type(screen.getByLabelText(/^Email/), 'x@synthetic-candidate.example.com');
    await userEvent.type(screen.getByLabelText(/Position/), 'QA');
    await userEvent.click(screen.getByRole('button', { name: 'Create candidate' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('A candidate with this email already exists');
  });

  it('HR sees the form; analysts are blocked', async () => {
    signedInAs(ME_ANALYST);
    renderWithProviders(<AppRoutes />, { route: '/candidates/new' });
    expect(await screen.findByText('You do not have access to this page')).toBeVisible();
  });
});

describe('Candidate details', () => {
  it('shows profile, cases, breadcrumbs and a create-case action', async () => {
    signedInAs(ME_HR, { '/candidates/cand-1': { status: 200, body: DETAIL } });
    const { container } = renderWithProviders(<AppRoutes />, { route: '/candidates/cand-1' });
    await screen.findByRole('heading', { name: 'Synthetic Ananya Rao', level: 1 });
    expect(screen.getByText('+91 98765 43210')).toBeVisible();
    expect(screen.getByRole('link', { name: 'BGV-2026-00001' })).toHaveAttribute('href', '/cases/case-1');
    expect(screen.getByRole('link', { name: 'Create BGV case' })).toHaveAttribute('href', '/cases/new?candidateId=cand-1');
    const crumbs = screen.getByRole('navigation', { name: 'Breadcrumb' });
    expect(within(crumbs).getByRole('link', { name: 'Candidates' })).toHaveAttribute('href', '/candidates');
    expect(within(crumbs).getByText('Candidate details')).toHaveAttribute('aria-current', 'page');
    expect(await axeViolations(container)).toEqual([]);
  });

  it('shows not-found for another organization’s candidate', async () => {
    signedInAs(ME_HR, { '/candidates/other': { status: 404, body: { status: 404 } } });
    renderWithProviders(<AppRoutes />, { route: '/candidates/other' });
    expect(await screen.findByText('Candidate unavailable')).toBeVisible();
  });
});
