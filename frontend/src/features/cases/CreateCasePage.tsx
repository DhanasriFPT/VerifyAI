import { useMemo, useState, type FormEvent } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import { Alert, Button, Card, Checkbox, ErrorState, Input, LoadingState, PageHeader, Select, useToast } from '../../design-system';
import { formatDate, isoDateFromToday } from '../../lib/format';
import { linkClass } from '../../lib/linkStyles';
import { fieldErrors, problemMessage } from '../../lib/problems';
import { useMe } from '../auth/useAuth';
import { useCandidate, useCandidates } from '../candidates/api';
import { CASE_STATUS_LABELS } from './caseStatus';
import { useCaseOptions, useCreateCase, type EvidenceType } from './api';
import { EvidenceSelector } from './EvidenceSelector';

const DEFAULT_EVIDENCE: EvidenceType[] = ['IDENTITY_DOCUMENT', 'EXPERIENCE_LETTER', 'DEGREE_CERTIFICATE'];

/** HR flow: candidate -> required evidence -> analyst -> HR owner -> due date -> create (draft). */
export function CreateCasePage() {
  const me = useMe().data;
  const navigate = useNavigate();
  const toast = useToast();
  const [params] = useSearchParams();
  const options = useCaseOptions();
  const candidates = useCandidates('');
  const create = useCreateCase();

  const [candidateId, setCandidateId] = useState(params.get('candidateId') ?? '');
  const [evidence, setEvidence] = useState<EvidenceType[]>(DEFAULT_EVIDENCE);
  const [analystId, setAnalystId] = useState('');
  const [hrId, setHrId] = useState<string | null>(null);
  const [dueDate, setDueDate] = useState(isoDateFromToday(14));
  const [touched, setTouched] = useState(false);
  const [anotherCase, setAnotherCase] = useState(false);
  const chosen = useCandidate(candidateId || undefined);
  const openCases = chosen.data?.id === candidateId ? chosen.data.cases.filter((x) => x.open) : [];
  const zohoLink = chosen.data?.id === candidateId ? chosen.data.external_links?.find((x) => x.provider === 'ZOHO_PEOPLE') : undefined;
  const candidateOptions = useMemo(() => {
    const items = (candidates.data?.items ?? []).map((c) => ({ value: c.id, label: `${c.full_name} (${c.candidate_code})` }));
    const d = chosen.data;
    if (d && !items.some((o) => o.value === d.id)) items.unshift({ value: d.id, label: `${d.full_name} (${d.candidate_code})` });
    return items;
  }, [candidates.data, chosen.data]);

  // Default HR owner: the signed-in recruiter, if they are one.
  const defaultHr = useMemo(
    () => options.data?.hr_recruiters.find((h) => h.id === me?.user.id)?.id ?? '',
    [options.data, me],
  );
  const effectiveHr = hrId ?? defaultHr;

  const clientErrors = {
    candidate_id: !candidateId
      ? 'Choose the candidate for this case'
      : openCases.length > 0 && !anotherCase
        ? 'This candidate already has an open case. Confirm below to create another one.'
        : undefined,
    required_evidence: evidence.length ? undefined : 'Select at least one type of evidence',
    assigned_hr_id: effectiveHr ? undefined : 'Select the HR recruiter who owns this case',
    due_date: !dueDate ? 'Choose a due date' : dueDate < isoDateFromToday(0) ? 'Due date cannot be in the past' : undefined,
  };
  const server = fieldErrors(create.error);
  const err = (k: keyof typeof clientErrors) => (touched ? clientErrors[k] : undefined) ?? server[k];

  const submit = (e: FormEvent) => {
    e.preventDefault();
    setTouched(true);
    if (Object.values(clientErrors).some(Boolean)) return;
    create.mutate(
      {
        candidate_id: candidateId,
        required_evidence: evidence,
        assigned_analyst_id: analystId || null,
        assigned_hr_id: effectiveHr,
        due_date: dueDate,
      },
      {
        onSuccess: (c) => {
          toast.success('BGV case created', `${c.case_reference} for ${c.candidate.full_name}`);
          navigate(`/cases/${c.id}`, { replace: true });
        },
      },
    );
  };

  if (options.isPending || candidates.isPending) return <LoadingState label="Loading case form" />;
  if (options.isError || candidates.isError)
    return <ErrorState description={problemMessage(options.error ?? candidates.error)} />;

  return (
    <>
      <PageHeader
        title="Create BGV case"
        description="The case starts as a draft. You can review it before sending the candidate their invitation."
      />
      <Card className="max-w-4xl">
        <form noValidate aria-label="Create BGV case" onSubmit={submit} className="flex flex-col gap-6">
          {create.isError && <Alert tone="error">{problemMessage(create.error)}</Alert>}

          <section aria-labelledby="step-candidate" className="flex flex-col gap-3">
            <h2 id="step-candidate" className="text-card-title text-ink">
              1. Candidate
            </h2>
            <Select
              label="Candidate"
              required
              placeholder="Select a candidate"
              value={candidateId}
              onChange={(e) => {
                setCandidateId(e.target.value);
                setAnotherCase(false);
              }}
              error={err('candidate_id')}
              options={candidateOptions}
              className="max-w-md"
            />
            {zohoLink && (
              <p className="text-meta text-ink-secondary">
                Imported from Zoho People (employee {zohoLink.external_employee_id}), last synced {formatDate(zohoLink.last_synced_at)}. The case uses the
                standard preliminary BGV workflow.
              </p>
            )}
            {openCases.length > 0 && (
              <Alert tone="warning">
                <p>
                  This candidate already has an open preliminary BGV case:{' '}
                  {openCases.map((x, i) => (
                    <span key={x.id}>
                      {i > 0 && ', '}
                      <Link to={`/cases/${x.id}`} className={linkClass}>
                        {x.case_reference}
                      </Link>{' '}
                      ({CASE_STATUS_LABELS[x.status]})
                    </span>
                  ))}
                  . Create another case only if a separate check is needed.
                </p>
                <Checkbox
                  className="mt-2"
                  label="Create another case for this candidate"
                  checked={anotherCase}
                  onChange={(e) => setAnotherCase(e.target.checked)}
                />
              </Alert>
            )}
          </section>

          <section aria-labelledby="step-evidence" className="flex flex-col gap-3">
            <h2 id="step-evidence" className="text-card-title text-ink">
              2. Select required evidence
            </h2>
            <EvidenceSelector
              options={options.data.evidence_types}
              value={evidence}
              onChange={setEvidence}
              error={err('required_evidence')}
            />
          </section>

          <section aria-labelledby="step-assign" className="flex flex-col gap-3">
            <h2 id="step-assign" className="text-card-title text-ink">
              3. Assign and schedule
            </h2>
            <div className="grid gap-4 md:grid-cols-3">
              <Select
                label="Assigned analyst"
                hint="Optional; can be assigned later"
                placeholder="Unassigned"
                value={analystId}
                onChange={(e) => setAnalystId(e.target.value)}
                options={options.data.analysts.map((a) => ({ value: a.id, label: a.full_name }))}
              />
              <Select
                label="Assigned HR"
                required
                placeholder="Select HR recruiter"
                value={effectiveHr}
                onChange={(e) => setHrId(e.target.value)}
                error={err('assigned_hr_id')}
                options={options.data.hr_recruiters.map((h) => ({ value: h.id, label: h.full_name }))}
              />
              <Input
                label="Due date"
                type="date"
                required
                min={isoDateFromToday(0)}
                value={dueDate}
                onChange={(e) => setDueDate(e.target.value)}
                error={err('due_date')}
              />
            </div>
          </section>

          <div className="flex flex-wrap gap-2 border-t border-border pt-4">
            <Button type="submit" loading={create.isPending}>
              Create case
            </Button>
            <Link
              to={candidateId ? `/candidates/${candidateId}` : '/cases'}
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
