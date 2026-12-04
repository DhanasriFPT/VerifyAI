import { QueryClient } from '@tanstack/react-query';
import { render } from '@testing-library/react';
import axe from 'axe-core';
import type { ReactElement } from 'react';
import { MemoryRouter } from 'react-router-dom';
import { vi } from 'vitest';
import { Providers } from '../app/providers';
import { ROUTER_FUTURE } from '../app/queryClient';

export function renderWithProviders(ui: ReactElement, { route = '/' }: { route?: string } = {}) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  return render(
    <Providers client={client}>
      <MemoryRouter initialEntries={[route]} future={ROUTER_FUTURE}>
        {ui}
      </MemoryRouter>
    </Providers>,
  );
}

type Handler = (url: string, init: RequestInit) => { status: number; body?: unknown };

/** Mock fetch with a small router; records calls for assertions. */
export function mockFetch(handler: Handler) {
  const spy = vi.fn(async (input: RequestInfo | URL, init: RequestInit = {}) => {
    const { status, body } = handler(String(input), init);
    return new Response(status === 204 ? null : JSON.stringify(body ?? {}), {
      status,
      headers: { 'Content-Type': status >= 400 ? 'application/problem+json' : 'application/json' },
    });
  });
  vi.stubGlobal('fetch', spy);
  return spy;
}

export async function axeViolations(container: Element) {
  // jsdom cannot compute colour contrast; contrast is checked in the Playwright suite instead.
  const result = await axe.run(container, { rules: { 'color-contrast': { enabled: false } } });
  return result.violations.map((v) => `${v.id}: ${v.help}`);
}

const ALL_PERMISSIONS = [
  'staff_portal:access', 'chat:access', 'dashboard:view', 'queues:view', 'candidates:read', 'candidates:manage', 'candidates:import',
  'cases:read', 'cases:manage', 'documents:read', 'reviews:read', 'reviews:manage', 'discrepancies:read', 'assistant:use', 'reports:read',
  'users:read', 'users:manage', 'audit:read', 'templates:read', 'templates:manage', 'integrations:read', 'integrations:manage',
  'integrations:sync', 'knowledge:manage', 'chat:manage',
];

const base = { organization: { id: 'o1', name: 'Demo Tenant (Synthetic)' } };

export const ME_ADMIN = {
  ...base,
  user: { id: 'u1', email: 'admin@demo.example.com', full_name: 'Synthetic Admin' },
  roles: ['ADMIN'],
  permissions: ALL_PERMISSIONS,
};

export const ME_HR = {
  ...base,
  user: { id: 'u2', email: 'hr@demo.example.com', full_name: 'Synthetic HR' },
  roles: ['HR_RECRUITER'],
  permissions: [
    'staff_portal:access', 'chat:access', 'dashboard:view', 'candidates:read', 'candidates:manage', 'candidates:import',
    'cases:read', 'cases:manage', 'reports:read', 'integrations:sync',
  ],
};

export const ME_ANALYST = {
  ...base,
  user: { id: 'u3', email: 'analyst@demo.example.com', full_name: 'Synthetic Analyst' },
  roles: ['BGV_ANALYST'],
  permissions: [
    'staff_portal:access', 'chat:access', 'dashboard:view', 'queues:view', 'candidates:read', 'cases:read',
    'documents:read', 'reviews:read', 'reviews:manage', 'discrepancies:read', 'assistant:use', 'reports:read',
    'templates:read', 'templates:manage',
  ],
};

export const ME_AUDITOR = {
  ...base,
  user: { id: 'u4', email: 'auditor@demo.example.com', full_name: 'Synthetic Auditor' },
  roles: ['AUDITOR'],
  permissions: [
    'staff_portal:access', 'chat:access', 'dashboard:view', 'cases:read', 'documents:read', 'discrepancies:read',
    'reports:read', 'audit:read', 'templates:read', 'integrations:read',
  ],
};

export const SUMMARY = {
  total_cases: 12,
  awaiting_consent: 2,
  awaiting_documents: 2,
  ai_processing: 1,
  extraction_review: 1,
  review_required: 3,
  clarification_pending: 1,
  ready_for_human_verification: 1,
  completed_preliminary_reviews: 1,
  no_mismatch_detected: 4,
  incomplete: 2,
  documents_requiring_review: 5,
};

export const EMPTY_QUEUES = { my_queue: [], unassigned: [], awaiting_candidate: [] };

export const EMPTY_OVERVIEW = { recent_cases: null, document_quality: null, open_discrepancies: null, processing_status: null };

type Me = typeof ME_ADMIN;

/** Signed-in API stub: /auth/me returns `me`; `routes` override by path or "METHOD path". */
export function signedInAs(me: Me, routes: Record<string, { status: number; body?: unknown }> = {}) {
  return mockFetch((url, init) => {
    const path = url.replace('/api/v1', '').split('?')[0] ?? '';
    const method = (init.method ?? 'GET').toUpperCase();
    const override = routes[`${method} ${path}`] ?? routes[path];
    if (override) return override;
    if (path === '/auth/me') return { status: 200, body: me };
    if (path === '/dashboard/summary') return { status: 200, body: SUMMARY };
    if (path === '/dashboard/queues') return { status: 200, body: EMPTY_QUEUES };
    if (path === '/dashboard/overview') return { status: 200, body: EMPTY_OVERVIEW };
    if (path === '/users') return { status: 200, body: { items: [], next_cursor: null } };
    if (path === '/audit-logs') return { status: 200, body: { items: [] } };
    if (path === '/candidates') return { status: 200, body: { items: [], next_cursor: null } };
    if (path === '/cases') return { status: 200, body: { items: [], next_cursor: null } };
    return { status: 404, body: { status: 404, title: 'Not found' } };
  });
}
