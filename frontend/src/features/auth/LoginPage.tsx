import { zodResolver } from '@hookform/resolvers/zod';
import { useForm } from 'react-hook-form';
import { Link, Navigate, useLocation, useNavigate } from 'react-router-dom';
import { z } from 'zod';
import { Alert, Button, LoadingState, Input } from '../../design-system';
import { ApiError } from '../../lib/api';
import { linkClass } from '../../lib/linkStyles';
import { AuthLayout } from './AuthLayout';
import { useLogin, useMe } from './useAuth';

const schema = z.object({
  email: z.string().trim().min(1, 'Enter your email address').email('Enter a valid email address'),
  password: z.string().min(1, 'Enter your password'),
});
type FormValues = z.infer<typeof schema>;

function loginErrorMessage(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.status === 401) return 'Invalid email or password.';
    if (error.status === 429) return 'Too many sign-in attempts. Please wait a few minutes and try again.';
  }
  return 'Sign-in is unavailable right now. Please try again.';
}

export function LoginPage() {
  const me = useMe();
  const login = useLogin();
  const navigate = useNavigate();
  const location = useLocation();
  const state = location.state as { from?: string; notice?: string } | null;
  const from = state?.from ?? '/';
  // Shown after a password reset or account activation.
  const notice = state?.notice;

  const {
    register,
    handleSubmit,
    formState: { errors },
  } = useForm<FormValues>({ resolver: zodResolver(schema), mode: 'onSubmit' });

  if (me.isPending) return <LoadingState label="Checking your session" />;
  if (me.data) return <Navigate to={from} replace />;

  const onSubmit = handleSubmit((values) =>
    login.mutate(values, { onSuccess: () => navigate(from, { replace: true }) }),
  );

  return (
    <AuthLayout
      title="Sign in to VerifyAI"
      below={
        <p className="mt-4 text-center text-body text-ink-secondary">
          New to VerifyAI?{' '}
          <Link to="/register" className={linkClass}>
            Register your organization
          </Link>
        </p>
      }
    >
      <form noValidate onSubmit={onSubmit} className="flex flex-col gap-4" aria-label="Sign in">
        {notice && !login.isError && <Alert tone="info">{notice}</Alert>}
        {login.isError && <Alert tone="error">{loginErrorMessage(login.error)}</Alert>}
        <Input
          label="Email"
          type="email"
          autoComplete="username"
          required
          error={errors.email?.message}
          {...register('email')}
        />
        <Input
          label="Password"
          type="password"
          autoComplete="current-password"
          required
          error={errors.password?.message}
          {...register('password')}
        />
        <div className="-mt-2 text-right">
          <Link to="/forgot-password" className={`${linkClass} text-meta`}>
            Forgot password?
          </Link>
        </div>
        <Button type="submit" loading={login.isPending} className="w-full">
          Sign in
        </Button>
      </form>
    </AuthLayout>
  );
}
