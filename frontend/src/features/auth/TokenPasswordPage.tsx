import { zodResolver } from '@hookform/resolvers/zod';
import { useEffect, useState } from 'react';
import { useForm } from 'react-hook-form';
import { Link, useLocation, useNavigate } from 'react-router-dom';
import { z } from 'zod';
import { Alert, Button, Input } from '../../design-system';
import { ApiError } from '../../lib/api';
import { linkClass } from '../../lib/linkStyles';
import { fieldErrors } from '../../lib/problems';
import { MIN_PASSWORD, tokenFromHash, useTokenPassword } from './accountApi';
import { AuthLayout } from './AuthLayout';

const newPasswordSchema = z
  .object({
    password: z
      .string()
      .min(MIN_PASSWORD, `Use at least ${MIN_PASSWORD} characters`)
      .max(256, 'Use at most 256 characters'),
    confirm: z.string().min(1, 'Confirm your password'),
  })
  .refine((v) => v.password === v.confirm, { path: ['confirm'], message: 'Passwords do not match' });
type FormValues = z.infer<typeof newPasswordSchema>;

const COPY = {
  reset: {
    title: 'Choose a new password',
    subtitle: 'Your new password replaces the old one and signs out your other sessions.',
    button: 'Change password',
    missing: 'Request a new password reset link.',
    retry: { to: '/forgot-password', label: 'Request a new link' },
  },
  activate: {
    title: 'Activate your account',
    subtitle: 'Create the password you will use to sign in to VerifyAI.',
    button: 'Activate account',
    missing: 'Ask your administrator to send you a new invitation.',
    retry: { to: '/login', label: 'Back to sign in' },
  },
} as const;

function failureMessage(error: unknown, kind: 'reset' | 'activate'): string {
  if (error instanceof ApiError) {
    if (error.status === 429) return 'Too many attempts. Please wait a few minutes and try again.';
    if (error.status === 410) {
      const reason = (error.problem as { reason?: string } | null)?.reason;
      const detail = error.problem?.detail ?? 'This link cannot be used.';
      return reason === 'expired' || reason === 'revoked' || reason === 'invalid'
        ? `${detail} ${COPY[kind].missing}`
        : detail;
    }
    if (error.status === 422) return error.problem?.detail ?? 'Check the password and try again.';
  }
  return 'This could not be completed right now. Please try again.';
}

/**
 * Landing page for single-use links from email: password reset (/reset-password#token=...) and
 * staff invitation activation (/activate-account#token=...). The token is read from the URL
 * fragment, kept in memory, removed from the address bar and sent only in the request body.
 */
export function TokenPasswordPage({ kind }: { kind: 'reset' | 'activate' }) {
  const location = useLocation();
  const navigate = useNavigate();
  const [token] = useState(() => tokenFromHash(location.hash));
  const submit = useTokenPassword(kind);
  const copy = COPY[kind];

  useEffect(() => {
    if (location.hash) navigate(location.pathname, { replace: true });
  }, [location.hash, location.pathname, navigate]);

  const {
    register,
    handleSubmit,
    formState: { errors },
  } = useForm<FormValues>({ resolver: zodResolver(newPasswordSchema) });

  const onSubmit = handleSubmit(({ password }) =>
    submit.mutate(
      { token, password },
      { onSuccess: (r) => navigate('/login', { replace: true, state: { notice: r.message } }) },
    ),
  );
  const serverField = fieldErrors(submit.error).password;

  return (
    <AuthLayout title={copy.title} subtitle={copy.subtitle}>
      {!token ? (
        <div className="flex flex-col gap-4">
          <Alert tone="error" title="This link is incomplete">
            Open the full link from your email. {copy.missing}
          </Alert>
          <Link to={copy.retry.to} className={linkClass}>
            {copy.retry.label}
          </Link>
        </div>
      ) : (
        <form noValidate onSubmit={onSubmit} className="flex flex-col gap-4" aria-label={copy.title}>
          {submit.isError && !serverField && (
            <Alert tone="error">
              {failureMessage(submit.error, kind)}{' '}
              {submit.error instanceof ApiError && submit.error.status === 410 && (
                <Link to={copy.retry.to} className={linkClass}>
                  {copy.retry.label}
                </Link>
              )}
            </Alert>
          )}
          <Input
            label="New password"
            type="password"
            autoComplete="new-password"
            required
            hint={`At least ${MIN_PASSWORD} characters. A long passphrase is best.`}
            error={errors.password?.message ?? serverField}
            {...register('password')}
          />
          <Input
            label="Confirm new password"
            type="password"
            autoComplete="new-password"
            required
            error={errors.confirm?.message}
            {...register('confirm')}
          />
          <Button type="submit" loading={submit.isPending} className="mt-2 w-full">
            {copy.button}
          </Button>
        </form>
      )}
    </AuthLayout>
  );
}
