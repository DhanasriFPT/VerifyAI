import { describe, expect, it } from 'vitest';
import { mockFetch } from '../test/utils';
import { ApiError, apiFetch } from './api';

describe('apiFetch', () => {
  it('sends the CSRF cookie as a header on unsafe methods only', async () => {
    document.cookie = 'verifyai_csrf=csrf-123; path=/';
    const spy = mockFetch(() => ({ status: 200, body: { ok: true } }));

    await apiFetch('/thing');
    await apiFetch('/thing', { method: 'POST', body: { a: 1 } });

    const getHeaders = spy.mock.calls[0]?.[1]?.headers as Record<string, string>;
    const postHeaders = spy.mock.calls[1]?.[1]?.headers as Record<string, string>;
    expect(getHeaders['X-CSRF-Token']).toBeUndefined();
    expect(postHeaders['X-CSRF-Token']).toBe('csrf-123');
    expect(spy.mock.calls[1]?.[1]?.credentials).toBe('same-origin');
    expect(spy.mock.calls[1]?.[0]).toBe('/api/v1/thing');
  });

  it('raises ApiError carrying RFC 7807 problem details', async () => {
    mockFetch(() => ({
      status: 403,
      body: { type: 'urn:verifyai:problem:permission_denied', title: 'You do not have permission', status: 403 },
    }));
    const err = await apiFetch('/users').catch((e: unknown) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect((err as ApiError).status).toBe(403);
    expect((err as ApiError).problem?.type).toBe('urn:verifyai:problem:permission_denied');
  });

  it('returns undefined for 204 responses', async () => {
    mockFetch(() => ({ status: 204 }));
    await expect(apiFetch('/auth/logout', { method: 'POST' })).resolves.toBeUndefined();
  });
});
