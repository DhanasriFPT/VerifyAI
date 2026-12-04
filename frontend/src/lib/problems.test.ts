import { describe, expect, it } from 'vitest';
import { ApiError } from './api';
import { problemMessage } from './problems';

describe('problemMessage', () => {
  it('tells the person to sign in again when the session has ended', () => {
    const error = new ApiError(401, { title: 'Authentication required', status: 401 });
    expect(problemMessage(error)).toBe('Your session has ended. Refresh the page and sign in again.');
  });
});
