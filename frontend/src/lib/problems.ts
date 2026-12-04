import { ApiError } from './api';

/** Field-level messages from an RFC 7807 validation problem, keyed by field name. */
export function fieldErrors(error: unknown): Record<string, string> {
  if (!(error instanceof ApiError) || !error.problem) return {};
  const out: Record<string, string> = {};
  for (const e of error.problem.errors ?? []) {
    const field = e.loc[e.loc.length - 1];
    if (typeof field === 'string') out[field] = e.msg.replace(/^Value error, /, '');
  }
  const single = (error.problem as { field?: unknown }).field;
  if (typeof single === 'string' && error.problem.detail) out[single] = error.problem.detail;
  return out;
}

/** A human-readable message for a failed request. */
export function problemMessage(error: unknown, fallback = 'Something went wrong. Please try again.'): string {
  if (error instanceof ApiError) {
    if (error.status === 401) return 'Your session has ended. Refresh the page and sign in again.';
    if (error.status === 403) return error.problem?.detail ?? 'You do not have permission to do this.';
    if (error.status === 404) return 'This record was not found. It may have been removed or belongs to another organization.';
    if (error.status === 409 || error.status === 422) return error.problem?.detail ?? error.problem?.title ?? fallback;
  }
  return fallback;
}
