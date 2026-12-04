import { screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it } from 'vitest';
import { AppRoutes } from '../../app/App';
import { axeViolations, ME_ADMIN, ME_AUDITOR, renderWithProviders, signedInAs } from '../../test/utils';
import type { Guide } from './KnowledgePage';

const guide: Guide = {
  id: 'g1', key: 'candidate-guide', version_no: 1, title: 'Candidate guide', category: 'Help', audiences: ['CANDIDATE', 'HR'],
  body: '## How to upload\nChoose a <b>file</b>.', content_sha256: 'a'.repeat(64), origin: 'STARTER', status: 'DRAFT',
  created_at: '2026-12-03T10:00:00Z', approved_by_name: null, approved_at: null,
};
const STATUS = {
  '/chat/health': {
    status: 200,
    body: {
      application: 'ok', database: 'ok', ai_provider: 'off', ai_model: null, embedding_provider: 'not_used', vector_retrieval: 'not_used',
      knowledge_index: 'empty', approved_guides: 0, max_messages: 30, window_seconds: 300, message_max_chars: 1000,
    },
  },
  '/chat/metrics': {
    status: 200,
    body: {
      days: 30, conversations: 4, questions: 9, answered: 7, refused: 1, insufficient_evidence: 1, failed: 0, average_latency_ms: 42,
      guide_questions: 2, guide_answers: 1, access_denied: 3, provider_errors: 0, feedback_up: 0, feedback_down: 0,
    },
  },
};
const bodyOf = (spy: ReturnType<typeof signedInAs>, path: string) => {
  const call = spy.mock.calls.find(([u, i]) => String(u).endsWith(path) && i?.method === 'POST');
  return call ? JSON.parse(String(call[1]?.body)) : undefined;
};

describe('Assistant guides', () => {
  it('a draft is approved only after it was read', async () => {
    const spy = signedInAs(ME_ADMIN, { ...STATUS, '/knowledge': { status: 200, body: [guide] }, 'POST /knowledge/g1/approve': { status: 200, body: guide } });
    renderWithProviders(<AppRoutes />, { route: '/knowledge' });
    expect(await screen.findByText('Draft')).toBeVisible();
    expect(await screen.findByText('No approved guides')).toBeVisible();
    expect(screen.getByText('1 of 2')).toBeVisible();
    await userEvent.click(screen.getByRole('button', { name: 'Read Candidate guide, version 1' }));
    expect(screen.getByText(/Choose a <b>file<\/b>/)).toBeVisible(); // plain text
    expect(screen.getByRole('button', { name: 'Approve' })).toBeDisabled();
    expect(await axeViolations(document.body)).toEqual([]);
    await userEvent.click(screen.getByLabelText(/I have read this text/));
    await userEvent.click(screen.getByRole('button', { name: 'Approve' }));
    await waitFor(() => expect(bodyOf(spy, '/approve')).toEqual({ content_sha256: 'a'.repeat(64), confirm: true }));
  });

  it('adds starter guides and edits a guide as a new version', async () => {
    const spy = signedInAs(ME_ADMIN, {
      'GET /knowledge': { status: 200, body: [guide] },
      'POST /knowledge': { status: 201, body: guide },
      'POST /knowledge/starter': { status: 200, body: { added: 8 } },
    });
    renderWithProviders(<AppRoutes />, { route: '/knowledge' });
    await userEvent.click(await screen.findByRole('button', { name: 'Add starter guides' }));
    await waitFor(() => expect(spy.mock.calls.some(([u]) => String(u).endsWith('/knowledge/starter'))).toBe(true));
    await userEvent.click(await screen.findByRole('button', { name: /^Read Candidate guide/ }));
    await userEvent.click(screen.getByRole('button', { name: 'Edit as new version' }));
    await userEvent.click(screen.getByLabelText('Auditor'));
    await userEvent.click(screen.getByRole('button', { name: 'Save draft' }));
    await waitFor(() => expect(bodyOf(spy, '/api/v1/knowledge')).toMatchObject({ key: 'candidate-guide', audiences: ['CANDIDATE', 'HR', 'AUDITOR'] }));
  });

  it('is for administrators only', async () => {
    signedInAs(ME_AUDITOR);
    renderWithProviders(<AppRoutes />, { route: '/knowledge' });
    expect(await screen.findByText('You do not have access to this page')).toBeVisible();
  });
});
