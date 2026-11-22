import { zodResolver } from '@hookform/resolvers/zod';
import { useForm } from 'react-hook-form';
import { Link, Navigate, useNavigate } from 'react-router-dom';
import { z } from 'zod';
import { Alert, Button, Input, LoadingState } from '../../design-system';
import { ApiError } from '../../lib/api';
import { linkClass } from '../../lib/linkStyles';
import { fieldErrors } from '../../lib/problems';
import { MIN_PASSWORD, normalizeDomain, useRegisterOrganization } from './accountApi';
import { AuthLayout } from './AuthLayout';
import { useMe } from './useAuth';

const DOMAIN_RE = /^([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$/;

const schema = z
  .object({
    organization_name: z.string().trim().min(2, 'Enter your organization name').max(200),
    company_domain: z
      .string()
      .trim()
      .min(1, "Enter your company's domain")
      .refine((v) => DOMAIN_RE.test(normalizeDomain(v)), "Enter a domain such as example.com"),
    admin_name: z.string().trim().min(1, 'Enter your full name').max(200),
    work_email: z.string().trim().min(1, 'Enter your work email').email('Enter a valid email address'),
    password: z.string().min(MIN_PASSWORD, `Use at least ${MIN_PASSWORD} characters`).max(256),
    confirm: z.string().min(1, 'Confirm your password'),
  })
  .refine((v) => v.password === v.confirm, { path: ['confirm'], message: 'Passwords do not match' })
  .refine(
    (v) => {
      const host = v.work_email.trim().toLowerCase().split('@')[1] ?? '';
      const domain = normalizeDomain(v.company_domain);
      return host === domain || host.endsWith(`.${domain}`);
    },
    { path: ['work_email'], message: 'Use your work email address on the company domain' },
  );
type FormValues = z.infer<typeof schema>;

function errorMessage(error: unknown): string | null {
  if (error instanceof ApiError) {
    if (error.status === 429) return 'Too many registration attempts. Please try again later.';
    if (error.status === 409 || error.status === 422) return null; // shown on the field
  }
  return 'Registration is unavailable right now. Please try again.';
}

/**
 * Self-registration for a new organization. The person registering becomes the organization's
 * administrator; there is no role choice here (the server enforces this too).
 */
export function RegisterOrganizationPage() {
  const me = useMe();
  const registerOrg = useRegisterOrganization();
  const navigate = useNavigate();
  const {
    register,
    handleSubmit,
    formState: { errors },
  } = useForm<FormValues>({ resolver: zodResolver(schema) });

  if (me.isPending) return <LoadingState label="Checking your session" />;
  if (me.data && !registerOrg.isSuccess) return <Navigate to="/" replace />;

  const server = fieldErrors(registerOrg.error);
  const general = registerOrg.isError ? errorMessage(registerOrg.error) : null;
  const onSubmit = handleSubmit((v) =>
    registerOrg.mutate(
      {
        organization_name: v.organization_name,
        company_domain: v.company_domain,
        admin_name: v.admin_name,
        work_email: v.work_email,
        password: v.password,
      },
      { onSuccess: () => navigate('/admin', { replace: true }) },
    ),
  );

  return (
    <AuthLayout
      wide
      title="Register your organization"
      subtitle="Create your organization's VerifyAI workspace. You will be its administrator."
      below={
        <p className="mt-4 text-center text-body text-ink-secondary">
          Already registered?{' '}
          <Link to="/login" className={linkClass}>
            Sign in
          </Link>
        </p>
      }
    >
      <form noValidate onSubmit={onSubmit} className="flex flex-col gap-4" aria-label="Register organization">
        {general && <Alert tone="error">{general}</Alert>}
        {registerOrg.isError && !general && Object.keys(server).length === 0 && (
          <Alert tone="error">Check the details and try again.</Alert>
        )}
        <Input
          label="Organization name"
          autoComplete="organization"
          required
          error={errors.organization_name?.message ?? server.organization_name}
          {...register('organization_name')}
        />
        <Input
          label="Company domain"
          required
          placeholder="example.com"
          hint="Your work email must use this domain."
          error={errors.company_domain?.message ?? server.company_domain}
          {...register('company_domain')}
        />
        <Input
          label="Your full name"
          autoComplete="name"
          required
          error={errors.admin_name?.message ?? server.admin_name}
          {...register('admin_name')}
        />
        <Input
          label="Work email"
          type="email"
          autoComplete="email"
          required
          error={errors.work_email?.message ?? server.work_email}
          {...register('work_email')}
        />
        <Input
          label="Password"
          type="password"
          autoComplete="new-password"
          required
          hint={`At least ${MIN_PASSWORD} characters. A long passphrase is best.`}
          error={errors.password?.message ?? server.password}
          {...register('password')}
        />
        <Input
          label="Confirm password"
          type="password"
          autoComplete="new-password"
          required
          error={errors.confirm?.message}
          {...register('confirm')}
        />
        <Button type="submit" loading={registerOrg.isPending} className="mt-2 w-full">
          Register organization
        </Button>
      </form>
    </AuthLayout>
  );
}
