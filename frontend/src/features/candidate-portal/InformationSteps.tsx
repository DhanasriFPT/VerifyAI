import { Pencil, Plus, Trash2 } from 'lucide-react';
import { useState, type FormEvent, type ReactNode } from 'react';
import { Alert, Button, Card, Checkbox, DetailList, EmptyState, ErrorState, Input, LoadingState, Textarea } from '../../design-system';
import { formatDate } from '../../lib/format';
import { fieldErrors, problemMessage } from '../../lib/problems';
import {
  candidateApi,
  useCandidateAction,
  useEducations,
  useEmployments,
  useOverview,
  useProfile,
  type Education,
  type EducationInput,
  type Employment,
  type EmploymentInput,
  type Profile,
  type ProfileInput,
  type RecordOnFile,
  type RecordReview,
} from './api';

type Values = Record<string, string>;
const blankToNull = (v: string | undefined) => (v && v.trim() ? v.trim() : null);

function useFormState(initial: Values) {
  const [values, setValues] = useState<Values>(initial);
  const bind = (name: string) => ({
    name,
    value: values[name] ?? '',
    onChange: (e: { target: { value: string } }) => setValues((v) => ({ ...v, [name]: e.target.value })),
  });
  return { values, setValues, bind };
}

function FormActions({ children }: { children: ReactNode }) {
  return <div className="mt-2 flex flex-wrap gap-3 sm:col-span-2">{children}</div>;
}

// --- personal information -------------------------------------------------------------------

function PersonalForm({ profile, onFile, onSaved }: { profile: Profile | null; onFile?: RecordOnFile | null; onSaved: () => void }) {
  const { values, bind } = useFormState({
    // A first-time form starts from the details on file; the candidate checks and saves them.
    full_name: profile?.full_name ?? onFile?.full_name ?? '',
    other_names: profile?.other_names ?? '',
    date_of_birth: profile?.date_of_birth ?? '',
    phone: profile?.phone ?? onFile?.phone ?? '',
    address_line1: profile?.address_line1 ?? '',
    address_line2: profile?.address_line2 ?? '',
    city: profile?.city ?? '',
    state: profile?.state ?? '',
    postal_code: profile?.postal_code ?? '',
    country: profile?.country ?? 'India',
    uan: '',
  });
  const [removeUan, setRemoveUan] = useState(false);
  const save = useCandidateAction((body: ProfileInput) => candidateApi.saveProfile(body));
  const errors = fieldErrors(save.error);

  const submit = (e: FormEvent) => {
    e.preventDefault();
    const body: ProfileInput = {
      full_name: values.full_name ?? '',
      other_names: blankToNull(values.other_names),
      date_of_birth: values.date_of_birth ?? '',
      phone: values.phone ?? '',
      address_line1: values.address_line1 ?? '',
      address_line2: blankToNull(values.address_line2),
      city: values.city ?? '',
      state: values.state ?? '',
      postal_code: values.postal_code ?? '',
      country: values.country ?? '',
    };
    // The UAN is write-only: send it only when entered (or explicitly removed).
    if (values.uan?.trim()) body.uan = values.uan.trim();
    else if (removeUan) body.uan = null;
    save.mutate(body, { onSuccess: onSaved });
  };

  return (
    <form noValidate onSubmit={submit} aria-label="Personal information" className="grid gap-4 sm:grid-cols-2">
      {save.isError && (
        <Alert tone="error" className="sm:col-span-2">
          {problemMessage(save.error, 'Check the highlighted fields and try again.')}
        </Alert>
      )}
      <Input label="Full name" required hint="As it appears on your documents" autoComplete="name" maxLength={200} error={errors.full_name} {...bind('full_name')} />
      <Input label="Other names" hint="Previous or alternative names, if any" maxLength={200} error={errors.other_names} {...bind('other_names')} />
      <Input label="Date of birth" required type="date" autoComplete="bday" error={errors.date_of_birth} {...bind('date_of_birth')} />
      <Input label="Phone" required type="tel" autoComplete="tel" maxLength={32} error={errors.phone} {...bind('phone')} />
      <Input label="Address line 1" required autoComplete="address-line1" maxLength={200} error={errors.address_line1} className="sm:col-span-2" {...bind('address_line1')} />
      <Input label="Address line 2" autoComplete="address-line2" maxLength={200} error={errors.address_line2} className="sm:col-span-2" {...bind('address_line2')} />
      <Input label="City" required autoComplete="address-level2" maxLength={120} error={errors.city} {...bind('city')} />
      <Input label="State" required autoComplete="address-level1" maxLength={120} error={errors.state} {...bind('state')} />
      <Input label="Postal code" required autoComplete="postal-code" maxLength={16} error={errors.postal_code} {...bind('postal_code')} />
      <Input label="Country" required autoComplete="country-name" maxLength={80} error={errors.country} {...bind('country')} />
      <Input
        label="UAN (Universal Account Number)"
        hint={
          profile?.uan_masked
            ? `Saved as ${profile.uan_masked}. Leave blank to keep it. Never enter your UAN/EPFO password or OTP.`
            : 'Optional, 12 digits. Only the number - never your UAN/EPFO password or OTP.'
        }
        inputMode="numeric"
        autoComplete="off"
        maxLength={14}
        error={errors.uan}
        {...bind('uan')}
      />
      {profile?.uan_masked && (
        <Checkbox
          className="self-end"
          label="Remove my saved UAN"
          checked={removeUan}
          onChange={(e) => setRemoveUan(e.target.checked)}
        />
      )}
      <FormActions>
        <Button type="submit" loading={save.isPending}>
          Save and continue
        </Button>
      </FormActions>
    </form>
  );
}

export function PersonalInfoStep({ onNext }: { onNext: () => void }) {
  const profile = useProfile();
  const overview = useOverview().data;
  if (profile.isPending) return <LoadingState label="Loading your details" />;
  if (profile.isError) return <ErrorState onRetry={() => void profile.refetch()} />;
  const onFile = overview?.record_on_file;
  return (
    <div className="flex flex-col gap-4">
      {onFile && <RecordOnFileCard onFile={onFile} review={overview?.record_review ?? null} organization={overview?.organization_name ?? ''} />}
      <Card title="Personal information" description="Fields marked * are required.">
        <PersonalForm profile={profile.data} onFile={onFile} onSaved={onNext} />
      </Card>
    </div>
  );
}

// --- shared list/editor pattern -------------------------------------------------------------

function EntryList<T extends { id: string }>({
  label,
  items,
  describe,
  onEdit,
  onRemove,
  removing,
}: {
  label: string;
  items: T[];
  describe: (item: T) => { title: string; meta: string };
  onEdit: (item: T) => void;
  onRemove: (item: T) => void;
  removing: string | null;
}) {
  return (
    <ul aria-label={label} className="flex flex-col divide-y divide-border rounded-md border border-border">
      {items.map((item) => {
        const d = describe(item);
        return (
          <li key={item.id} className="flex flex-wrap items-center justify-between gap-3 p-3">
            <div className="min-w-0">
              <p className="text-body font-semibold text-ink">{d.title}</p>
              <p className="text-meta text-ink-secondary">{d.meta}</p>
            </div>
            <div className="flex gap-2">
              <Button variant="secondary" onClick={() => onEdit(item)} aria-label={`Edit ${d.title}`}>
                <Pencil aria-hidden="true" width={16} height={16} />
                Edit
              </Button>
              <Button variant="ghost" loading={removing === item.id} onClick={() => onRemove(item)} aria-label={`Remove ${d.title}`}>
                <Trash2 aria-hidden="true" width={16} height={16} />
                Remove
              </Button>
            </div>
          </li>
        );
      })}
    </ul>
  );
}

// --- employment -------------------------------------------------------------------------------

function EmploymentForm({ initial, onDone }: { initial: Employment | null; onDone: () => void }) {
  const { values, bind } = useFormState({
    employer_name: initial?.employer_name ?? '',
    employee_id: initial?.employee_id ?? '',
    designation: initial?.designation ?? '',
    start_date: initial?.start_date ?? '',
    end_date: initial?.end_date ?? '',
    location: initial?.location ?? '',
  });
  const [current, setCurrent] = useState(initial ? initial.end_date === null : false);
  const save = useCandidateAction((body: EmploymentInput) =>
    initial ? candidateApi.updateEmployment({ id: initial.id, body }) : candidateApi.addEmployment(body),
  );
  const errors = fieldErrors(save.error);
  const submit = (e: FormEvent) => {
    e.preventDefault();
    save.mutate(
      {
        employer_name: values.employer_name ?? '',
        employee_id: blankToNull(values.employee_id),
        designation: values.designation ?? '',
        start_date: values.start_date ?? '',
        end_date: current ? null : blankToNull(values.end_date),
        location: blankToNull(values.location),
      },
      { onSuccess: onDone },
    );
  };
  return (
    <form noValidate onSubmit={submit} aria-label={initial ? 'Edit employer' : 'Add employer'} className="grid gap-4 sm:grid-cols-2">
      {save.isError && <Alert tone="error" className="sm:col-span-2">{problemMessage(save.error, 'Check the highlighted fields and try again.')}</Alert>}
      <Input label="Employer" required maxLength={200} error={errors.employer_name} {...bind('employer_name')} />
      <Input label="Employee ID" maxLength={64} error={errors.employee_id} {...bind('employee_id')} />
      <Input label="Designation" required maxLength={120} error={errors.designation} {...bind('designation')} />
      <Input label="Location" maxLength={120} error={errors.location} {...bind('location')} />
      <Input label="Start date" required type="date" error={errors.start_date} {...bind('start_date')} />
      <Input label="End date" type="date" disabled={current} error={errors.end_date} {...bind('end_date')} />
      <Checkbox className="sm:col-span-2" label="I currently work here" checked={current} onChange={(e) => setCurrent(e.target.checked)} />
      <FormActions>
        <Button type="submit" loading={save.isPending}>
          {initial ? 'Save employer' : 'Add employer'}
        </Button>
        <Button variant="secondary" onClick={onDone}>
          Cancel
        </Button>
      </FormActions>
    </form>
  );
}

export function EmploymentStep({ required, onNext }: { required: boolean; onNext: () => void }) {
  const list = useEmployments();
  const [editing, setEditing] = useState<Employment | 'new' | null>(null);
  const remove = useCandidateAction((id: string) => candidateApi.removeEmployment(id));
  if (list.isPending) return <LoadingState label="Loading employment history" />;
  if (list.isError) return <ErrorState onRetry={() => void list.refetch()} />;
  const items = list.data;
  return (
    <Card
      title="Employment history"
      description="Add each employer, most recent first. You can add more than one."
      actions={
        editing === null && (
          <Button variant="secondary" onClick={() => setEditing('new')}>
            <Plus aria-hidden="true" width={16} height={16} />
            Add employer
          </Button>
        )
      }
    >
      <div className="flex flex-col gap-4">
        {remove.isError && <Alert tone="error">{problemMessage(remove.error)}</Alert>}
        {editing !== null ? (
          <EmploymentForm key={editing === 'new' ? 'new' : editing.id} initial={editing === 'new' ? null : editing} onDone={() => setEditing(null)} />
        ) : items.length === 0 ? (
          <EmptyState
            title="No employers added"
            description={required ? 'Add at least one employer.' : 'If you have not been employed before, you can continue.'}
          />
        ) : (
          <EntryList
            label="Employers"
            items={items}
            describe={(e) => ({
              title: `${e.employer_name} - ${e.designation}`,
              meta: `${formatDate(e.start_date)} to ${e.end_date ? formatDate(e.end_date) : 'present'}${e.location ? ` · ${e.location}` : ''}${e.employee_id ? ` · Employee ID ${e.employee_id}` : ''}`,
            })}
            onEdit={setEditing}
            onRemove={(e) => remove.mutate(e.id)}
            removing={remove.isPending ? (remove.variables ?? null) : null}
          />
        )}
        {editing === null && (
          <div>
            <Button disabled={required && items.length === 0} onClick={onNext}>
              Continue
            </Button>
          </div>
        )}
      </div>
    </Card>
  );
}

// --- education --------------------------------------------------------------------------------

function EducationForm({ initial, onDone }: { initial: Education | null; onDone: () => void }) {
  const { values, bind } = useFormState({
    institution: initial?.institution ?? '',
    university: initial?.university ?? '',
    degree: initial?.degree ?? '',
    specialization: initial?.specialization ?? '',
    registration_number: initial?.registration_number ?? '',
    graduation_year: initial ? String(initial.graduation_year) : '',
  });
  const save = useCandidateAction((body: EducationInput) =>
    initial ? candidateApi.updateEducation({ id: initial.id, body }) : candidateApi.addEducation(body),
  );
  const errors = fieldErrors(save.error);
  const submit = (e: FormEvent) => {
    e.preventDefault();
    save.mutate(
      {
        institution: values.institution ?? '',
        university: blankToNull(values.university),
        degree: values.degree ?? '',
        specialization: blankToNull(values.specialization),
        registration_number: blankToNull(values.registration_number),
        graduation_year: Number(values.graduation_year),
      },
      { onSuccess: onDone },
    );
  };
  return (
    <form noValidate onSubmit={submit} aria-label={initial ? 'Edit qualification' : 'Add qualification'} className="grid gap-4 sm:grid-cols-2">
      {save.isError && <Alert tone="error" className="sm:col-span-2">{problemMessage(save.error, 'Check the highlighted fields and try again.')}</Alert>}
      <Input label="Institution" required maxLength={200} error={errors.institution} {...bind('institution')} />
      <Input label="University" maxLength={200} error={errors.university} {...bind('university')} />
      <Input label="Degree" required maxLength={120} error={errors.degree} {...bind('degree')} />
      <Input label="Specialization" maxLength={120} error={errors.specialization} {...bind('specialization')} />
      <Input label="Registration number" maxLength={64} error={errors.registration_number} {...bind('registration_number')} />
      <Input label="Graduation year" required inputMode="numeric" maxLength={4} error={errors.graduation_year} {...bind('graduation_year')} />
      <FormActions>
        <Button type="submit" loading={save.isPending}>
          {initial ? 'Save qualification' : 'Add qualification'}
        </Button>
        <Button variant="secondary" onClick={onDone}>
          Cancel
        </Button>
      </FormActions>
    </form>
  );
}

export function EducationStep({
  required,
  onNext,
  nextLabel,
  nextLoading,
  nextError,
}: {
  required: boolean;
  onNext: () => void;
  nextLabel: string;
  nextLoading?: boolean;
  nextError?: string | null;
}) {
  const list = useEducations();
  const [editing, setEditing] = useState<Education | 'new' | null>(null);
  const remove = useCandidateAction((id: string) => candidateApi.removeEducation(id));
  if (list.isPending) return <LoadingState label="Loading education history" />;
  if (list.isError) return <ErrorState onRetry={() => void list.refetch()} />;
  const items = list.data;
  return (
    <Card
      title="Education history"
      description="Add your qualifications, highest first."
      actions={
        editing === null && (
          <Button variant="secondary" onClick={() => setEditing('new')}>
            <Plus aria-hidden="true" width={16} height={16} />
            Add qualification
          </Button>
        )
      }
    >
      <div className="flex flex-col gap-4">
        {remove.isError && <Alert tone="error">{problemMessage(remove.error)}</Alert>}
        {editing !== null ? (
          <EducationForm key={editing === 'new' ? 'new' : editing.id} initial={editing === 'new' ? null : editing} onDone={() => setEditing(null)} />
        ) : items.length === 0 ? (
          <EmptyState title="No qualifications added" description={required ? 'Add at least one qualification.' : undefined} />
        ) : (
          <EntryList
            label="Qualifications"
            items={items}
            describe={(e) => ({
              title: `${e.degree}${e.specialization ? ` (${e.specialization})` : ''}`,
              meta: `${e.institution}${e.university ? `, ${e.university}` : ''} · ${e.graduation_year}${e.registration_number ? ` · Reg. no. ${e.registration_number}` : ''}`,
            })}
            onEdit={setEditing}
            onRemove={(e) => remove.mutate(e.id)}
            removing={remove.isPending ? (remove.variables ?? null) : null}
          />
        )}
        {nextError && <Alert tone="error">{nextError}</Alert>}
        {editing === null && (
          <div>
            <Button disabled={required && items.length === 0} loading={nextLoading} onClick={onNext}>
              {nextLabel}
            </Button>
          </div>
        )}
      </div>
    </Card>
  );
}

// --- details on file -------------------------------------------------------------------------

function RecordOnFileCard({ onFile, review, organization }: { onFile: RecordOnFile; review: RecordReview | null; organization: string }) {
  const [correcting, setCorrecting] = useState(false);
  const [note, setNote] = useState('');
  const send = useCandidateAction((body: { confirmed: boolean; note?: string | null }) => candidateApi.reviewRecord(body));
  const errors = fieldErrors(send.error);
  const source = onFile.source === 'HR_SYSTEM' ? `${organization}'s HR system${onFile.source_name ? ` (${onFile.source_name})` : ''}` : organization;

  return (
    <Card title="Details your employer has on file" description={`From ${source}. Check them; you cannot change them here.`}>
      <div className="flex flex-col gap-4">
        <DetailList
          items={[
            ['Name', onFile.full_name],
            ['Email', <span className="break-all">{onFile.email}</span>],
            ['Phone', onFile.phone ?? '-'],
            ['Position', onFile.position ?? '-'],
            ['Department', onFile.department ?? '-'],
            ['Location', onFile.location ?? '-'],
            ['Joining date', formatDate(onFile.expected_joining_date)],
          ]}
        />
        {review && !correcting && (
          <Alert tone="info">
            {review.confirmed
              ? `You confirmed these details on ${formatDate(review.reviewed_at)}.`
              : `You told HR on ${formatDate(review.reviewed_at)}: “${review.note ?? ''}”. HR will correct the details.`}
          </Alert>
        )}
        {send.isError && !correcting && <Alert tone="error">{problemMessage(send.error)}</Alert>}
        {correcting ? (
          <form
            noValidate
            aria-label="Tell HR what is wrong"
            className="flex flex-col gap-3"
            onSubmit={(e) => {
              e.preventDefault();
              send.mutate({ confirmed: false, note }, { onSuccess: () => setCorrecting(false) });
            }}
          >
            <Textarea
              label="What is wrong?"
              required
              hint="For example: the department or your phone number. Do not enter passwords or ID numbers."
              maxLength={1000}
              rows={3}
              value={note}
              onChange={(e) => setNote(e.target.value)}
              error={errors.note ?? (send.isError ? problemMessage(send.error) : undefined)}
            />
            <div className="flex flex-wrap gap-3">
              <Button type="submit" loading={send.isPending} disabled={!note.trim()}>
                Send to HR
              </Button>
              <Button type="button" variant="ghost" onClick={() => setCorrecting(false)}>
                Cancel
              </Button>
            </div>
          </form>
        ) : (
          <div className="flex flex-wrap gap-3">
            {!review?.confirmed && (
              <Button variant="secondary" loading={send.isPending} onClick={() => send.mutate({ confirmed: true })}>
                These details are correct
              </Button>
            )}
            <Button variant="ghost" onClick={() => setCorrecting(true)}>
              Something is wrong
            </Button>
          </div>
        )}
      </div>
    </Card>
  );
}
