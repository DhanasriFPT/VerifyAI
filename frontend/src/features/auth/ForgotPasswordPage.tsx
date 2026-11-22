import { zodResolver } from '@hookform/resolvers/zod';
import { useForm } from 'react-hook-form';
import { Link } from 'react-router-dom';
import { z } from 'zod';
import { Alert, Button, Input } from '../../design-system';
import { ApiError } from '../../lib/api';
import { linkClass } from '../../lib/linkStyles';
import { useForgotPassword } from './accountApi';
import { AuthLayout } from './AuthLayout';

const schema = z.object({
  email: z.string().trim().min(1, 'Enter your email address').email('Enter a valid email address'),
});

export function ForgotPasswordPage() {
  const forgot = useForgotPassword();
  const {
    register,
    handleSubmit,
    formState: { errors },
  } = useForm<z.infer<typeof schema>>({ resolver: zodResolver(schema) });

  const back = (
    <p className="mt-4 text-center text-body text-ink-secondary">
      <Link to="/login" className={linkClass}>
        Back to sign in
      </Link>
    </p>
  );

  return (
    <AuthLayout
      title="Reset your password"
      subtitle="Enter your account email and we will send you a link to choose a new password."
      below={back}
    >
      {forgot.isSuccess ? (
        // The same message is shown whether or not the account exists.
        <Alert tone="info" title="Check your email">
          {forgot.data.message} The link expires soon and can be used once.
        </Alert>
      ) : (
        <form
          noValidate
          onSubmit={handleSubmit(({ email }) => forgot.mutate(email))}
          className="flex flex-col gap-4"
          aria-label="Reset password"
        >
          {forgot.isError && (
            <Alert tone="error">
              {forgot.error instanceof ApiError && forgot.error.status === 429
                ? 'Too many requests. Please wait a few minutes and try again.'
                : 'This could not be sent right now. Please try again.'}
            </Alert>
          )}
          <Input
            label="Email"
            type="email"
            autoComplete="username"
            required
            error={errors.email?.message}
            {...register('email')}
          />
          <Button type="submit" loading={forgot.isPending} className="mt-2 w-full">
            Send reset link
          </Button>
        </form>
      )}
    </AuthLayout>
  );
}
