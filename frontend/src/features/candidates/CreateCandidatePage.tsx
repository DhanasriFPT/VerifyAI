import { zodResolver } from '@hookform/resolvers/zod';
import { useForm } from 'react-hook-form';
import { Link, useNavigate } from 'react-router-dom';
import { z } from 'zod';
import { Alert, Button, Card, Input, PageHeader } from '../../design-system';
import { fieldErrors, problemMessage } from '../../lib/problems';
import { useCreateCandidate } from './api';

const optional = z
  .string()
  .trim()
  .max(120, 'Use 120 characters or fewer')
  .transform((v) => v || null);

const schema = z.object({
  full_name: z.string().trim().min(1, 'Enter the candidate name').max(200),
  email: z.string().trim().min(1, 'Enter an email address').email('Enter a valid email address'),
  phone: z
    .string()
    .trim()
    .refine((v) => v === '' || (/^\+?[0-9][0-9 -]{5,22}$/.test(v) && /^(\D*\d){7,15}\D*$/.test(v)), {
      message: 'Enter 7-15 digits, optionally starting with +',
    })
    .transform((v) => v || null),
  position: z.string().trim().min(1, 'Enter the position').max(120),
  department: optional,
  location: optional,
  expected_joining_date: z.string().transform((v) => v || null),
});

type FormIn = z.input<typeof schema>;
type FormOut = z.output<typeof schema>;

export function CreateCandidatePage() {
  const navigate = useNavigate();
  const create = useCreateCandidate();
  const {
    register,
    handleSubmit,
    formState: { errors },
  } = useForm<FormIn, unknown, FormOut>({
    resolver: zodResolver(schema),
    defaultValues: { phone: '', department: '', location: '', expected_joining_date: '' },
  });
  const server = fieldErrors(create.error);
  const err = (k: keyof FormIn) => errors[k]?.message ?? server[k];

  return (
    <>
      <PageHeader
        title="Create candidate"
        description="Use only the information needed for the preliminary BGV. The candidate reviews a consent notice before anything else is collected."
      />
      <Card className="max-w-3xl">
        <form
          noValidate
          aria-label="Create candidate"
          className="grid gap-4 md:grid-cols-2"
          onSubmit={handleSubmit((values) =>
            create.mutate(values, { onSuccess: (c) => navigate(`/candidates/${c.id}`, { replace: true }) }),
          )}
        >
          {create.isError && (
            <Alert tone="error" className="md:col-span-2">
              {problemMessage(create.error)}
            </Alert>
          )}
          <Input label="Full name" required autoComplete="off" error={err('full_name')} {...register('full_name')} />
          <Input label="Email" type="email" required autoComplete="off" error={err('email')} {...register('email')} />
          <Input label="Phone" type="tel" hint="Optional" autoComplete="off" error={err('phone')} {...register('phone')} />
          <Input label="Position" required error={err('position')} {...register('position')} />
          <Input label="Department" hint="Optional" error={err('department')} {...register('department')} />
          <Input label="Location" hint="Optional" error={err('location')} {...register('location')} />
          <Input
            label="Expected joining date"
            type="date"
            hint="Optional"
            error={err('expected_joining_date')}
            {...register('expected_joining_date')}
          />
          <p className="text-meta text-ink-secondary md:col-span-2">
            A candidate ID is assigned automatically when the record is created.
          </p>
          <div className="flex flex-wrap gap-2 md:col-span-2">
            <Button type="submit" loading={create.isPending}>
              Create candidate
            </Button>
            <Link
              to="/candidates"
              className="focus-ring inline-flex h-10 items-center rounded-md px-4 text-button text-ink hover:bg-canvas"
            >
              Cancel
            </Link>
          </div>
        </form>
      </Card>
    </>
  );
}
