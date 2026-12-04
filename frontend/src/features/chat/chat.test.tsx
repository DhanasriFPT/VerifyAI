import { screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it } from 'vitest';
import { AppRoutes } from '../../app/App';
import { axeViolations, ME_HR, mockFetch, renderWithProviders, signedInAs } from '../../test/utils';
import { VerifyAIChat } from './VerifyAIChat';

const CASE = { id: 'c1', reference: 'BGV-2026-00001', candidate_name: 'Synthetic Person' };
const suggestions = (c: typeof CASE | null = CASE) => ({
  prompts: ['Which documents are missing?'], case: c, disclaimer: 'x', max_chars: 1000,
});
const conversation = (c: typeof CASE | null = CASE) => ({
  id: 'v1', title: 'New conversation', case: c, created_at: '2026-12-03T10:00:00Z', updated_at: '2026-12-03T10:00:00Z', messages: [],
});
const result = {
  conversation: { ...conversation(), messages: undefined },
  question: { id: 'm1', sender: 'USER', type: 'QUESTION', content: 'Which documents are missing?', reply: null, created_at: '2026-12-03T10:00:00Z' },
  answer: {
    id: 'm2', sender: 'ASSISTANT', type: 'ANSWER', content: '1 required document is missing.', created_at: '2026-12-03T10:00:00Z',
    reply: {
      answer: '1 required document is missing.',
      facts: [{ text: 'Not received: <b>Payslip</b>.', source_id: 'c1', source_type: 'REQUIREMENTS' }],
      discrepancies: [{ field: 'Designation differs', entered_value: 'QA Engineer', evidence_value: 'Quality Engineer', explanation: 'The designations differ.', requires_human_review: true }],
      explanations: [{ text: 'The two titles are worded differently.', source_ids: ['c1'] }],
      suggested_actions: [{ label: 'Follow up on documents', reason: 'Not submitted yet.', link: '/cases/c1?tab=documents', requires_confirmation: true }],
      citations: [{ source_id: 'c1', source_type: 'REQUIREMENTS', display_label: 'Required documents' }],
      confidence: 'supported', warning: null,
    },
  },
};

/** The chat API under `prefix`; `send` decides the reply to a message. */
function api(prefix: string, send: () => { status: number; body?: unknown } = () => ({ status: 200, body: result })) {
  return mockFetch((url, init) => {
    const path = url.replace('/api/v1', '').split('?')[0];
    const method = init.method ?? 'GET';
    if (path === `${prefix}/suggestions`) return { status: 200, body: suggestions(url.includes('case_id') || prefix.includes('candidate') ? CASE : null) };
    if (path === `${prefix}/conversations` && method === 'POST') return { status: 201, body: conversation() };
    if (path === `${prefix}/conversations`) return { status: 200, body: [conversation()] };
    if (path === `${prefix}/conversations/v1/messages`) return send();
    if (path === `${prefix}/messages/m2/feedback`) return { status: 204 };
    if (path === `${prefix}/conversations/v1` && method === 'PATCH') return { status: 204 };
    if (path === `${prefix}/conversations/v1`) return { status: 200, body: conversation() };
    return { status: 404, body: { status: 404, title: 'Not found' } };
  });
}

const openChat = () => userEvent.click(screen.getByRole('button', { name: 'Ask VerifyAI' }));

describe('VerifyAI chat', () => {
  it('asks nothing of the server until it is opened', () => {
    const spy = api('/chat');
    renderWithProviders(<VerifyAIChat mode="staff" pageCaseId="c1" />);
    expect(spy).not.toHaveBeenCalled();
  });

  it('answers with separate data, sources and suggestions, as plain text', async () => {
    const spy = api('/chat');
    renderWithProviders(<VerifyAIChat mode="staff" pageCaseId="c1" />);
    await openChat();
    expect(await screen.findByText(/About case/)).toHaveTextContent('BGV-2026-00001 · Synthetic Person');
    await userEvent.click(await screen.findByRole('button', { name: 'Which documents are missing?' }));
    expect(await screen.findByText('1 required document is missing.')).toBeVisible();
    expect(screen.getByText('Recorded data')).toBeVisible();
    expect(screen.getByText('Not received: <b>Payslip</b>.')).toBeVisible(); // not rendered as HTML
    expect(screen.getByText('Requires manual review')).toBeVisible();
    expect(screen.getByText('AI explanation')).toBeVisible();
    expect(screen.getByText('The two titles are worded differently.')).toBeVisible();
    expect(screen.getByText('Suggested action (you decide)')).toBeVisible();
    expect(screen.getByRole('link', { name: 'Follow up on documents' })).toHaveAttribute('href', '/cases/c1?tab=documents');
    expect(screen.getByText('Required documents')).toBeVisible();
    const create = spy.mock.calls.find(([u, i]) => String(u).endsWith('/chat/conversations') && i?.method === 'POST');
    expect(JSON.parse(String(create?.[1]?.body))).toEqual({ case_id: 'c1' });
    expect(await axeViolations(document.body)).toEqual([]);
  });

  it('lets staff remove the case context', async () => {
    const spy = api('/chat');
    renderWithProviders(<VerifyAIChat mode="staff" pageCaseId="c1" />);
    await openChat();
    await userEvent.click(await screen.findByRole('button', { name: 'Remove case context' }));
    expect(await screen.findByText('No case selected.')).toBeVisible();
    await userEvent.type(screen.getByLabelText(/Your question/), 'hello{Enter}');
    await waitFor(() => {
      const create = spy.mock.calls.find(([u, i]) => String(u).endsWith('/chat/conversations') && i?.method === 'POST');
      expect(JSON.parse(String(create?.[1]?.body))).toEqual({ case_id: null });
    });
  });

  it('sends nothing case-related for candidates and uses their own endpoints', async () => {
    const spy = api('/candidate/chat');
    renderWithProviders(<VerifyAIChat mode="candidate" />);
    await openChat();
    expect(await screen.findByText(/About case/)).toBeVisible();
    expect(screen.queryByRole('button', { name: 'Remove case context' })).not.toBeInTheDocument();
    await userEvent.click(await screen.findByRole('button', { name: 'Which documents are missing?' }));
    expect(await screen.findByText('1 required document is missing.')).toBeVisible();
    expect(spy.mock.calls.every(([u]) => String(u).startsWith('/api/v1/candidate/chat'))).toBe(true);
    const create = spy.mock.calls.find(([, i]) => i?.method === 'POST');
    expect(JSON.parse(String(create?.[1]?.body))).toEqual({});
  });

  it('shows an error and retries', async () => {
    let calls = 0;
    api('/chat', () => (++calls === 1 ? { status: 429, body: { status: 429, title: 'Too many' } } : { status: 200, body: result }));
    renderWithProviders(<VerifyAIChat mode="staff" pageCaseId="c1" />);
    await openChat();
    await userEvent.click(await screen.findByRole('button', { name: 'Which documents are missing?' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Too many questions');
    await userEvent.click(screen.getByRole('button', { name: 'Try again' }));
    expect(await screen.findByText('1 required document is missing.')).toBeVisible();
  });

  it('opens and archives earlier conversations', async () => {
    const spy = api('/chat');
    renderWithProviders(<VerifyAIChat mode="staff" />);
    await openChat();
    await userEvent.click(screen.getByRole('button', { name: 'History' }));
    await userEvent.click(await screen.findByRole('button', { name: /Archive conversation/ }));
    await waitFor(() => expect(spy.mock.calls.some(([, i]) => i?.method === 'PATCH')).toBe(true));
    await userEvent.click(screen.getByRole('button', { name: /^New conversation BGV/ }));
    expect(await screen.findByText(/About case/)).toBeVisible();
  });

  it('copies an answer as text and takes feedback once', async () => {
    const spy = api('/chat');
    const user = userEvent.setup(); // provides a clipboard
    renderWithProviders(<VerifyAIChat mode="staff" pageCaseId="c1" />);
    await openChat();
    await user.click(await screen.findByRole('button', { name: 'Which documents are missing?' }));
    await user.click(await screen.findByRole('button', { name: 'Copy answer' }));
    expect(await screen.findByText('Copied.')).toBeVisible();
    const text = await navigator.clipboard.readText();
    expect(text).toContain('1 required document is missing.');
    expect(text).toContain('Sources:\n- Required documents');
    await user.click(screen.getByRole('button', { name: 'Not helpful' }));
    await user.click(screen.getByLabelText('Something is missing'));
    expect(await axeViolations(document.body)).toEqual([]);
    await user.click(screen.getByRole('button', { name: 'Send feedback' }));
    expect(await screen.findByText('Thank you for your feedback.')).toBeVisible();
    expect(screen.getByRole('button', { name: 'Helpful' })).toBeDisabled();
    const call = spy.mock.calls.find(([u]) => String(u).endsWith('/feedback'));
    expect(JSON.parse(String(call?.[1]?.body))).toEqual({ rating: 'DOWN', reason: 'INCOMPLETE', comment: null });
  });

  it('is available to signed-in staff and closes with Escape', async () => {
    signedInAs(ME_HR, { '/chat/suggestions': { status: 200, body: suggestions(null) } });
    renderWithProviders(<AppRoutes />, { route: '/' });
    await userEvent.click(await screen.findByRole('button', { name: 'Ask VerifyAI' }));
    expect(await screen.findByRole('dialog', { name: 'VerifyAI Assistant' })).toBeVisible();
    await userEvent.keyboard('{Escape}');
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
    expect(screen.getByRole('button', { name: 'Ask VerifyAI' })).toHaveFocus();
  });
});
