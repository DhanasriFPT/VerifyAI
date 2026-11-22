import { CheckCircle2, Circle, FileText, Trash2 } from 'lucide-react';
import { useState } from 'react';
import { Alert, Button, Card, ErrorState, LoadingState, Select, StatusBadge, formatBytes } from '../../design-system';
import { formatDateTime } from '../../lib/format';
import { problemMessage } from '../../lib/problems';
import type { EvidenceType } from '../cases/api';
import {
  candidateApi,
  useCandidateAction,
  useDocuments,
  useEducations,
  useEmployments,
  type CandidateDocument,
  type ChecklistItem,
  type Education,
  type Employment,
  type Overview,
} from './api';
import { FILE_HINT, FilePickButton } from './shared';

const EDUCATION_TYPES: EvidenceType[] = ['DEGREE_CERTIFICATE', 'MARKSHEET'];
const EMPLOYER_TYPES: EvidenceType[] = [
  'OFFER_LETTER',
  'EXPERIENCE_LETTER',
  'RELIEVING_LETTER',
  'PAYSLIP',
  'UAN_EPFO_EVIDENCE',
];

function DocumentRow({
  item,
  documents,
  employments,
  educations,
  maxBytes,
}: {
  item: ChecklistItem;
  documents: CandidateDocument[];
  employments: Employment[];
  educations: Education[];
  maxBytes: number;
}) {
  const [link, setLink] = useState('');
  const upload = useCandidateAction(candidateApi.upload);
  const replace = useCandidateAction(candidateApi.addVersion);
  const remove = useCandidateAction(candidateApi.removeDocument);
  const error = upload.error ?? replace.error ?? remove.error;
  const headingId = `doc-${item.document_type}`;

  const linkOptions = EMPLOYER_TYPES.includes(item.document_type)
    ? employments.map((e) => ({ value: e.id, label: e.employer_name }))
    : EDUCATION_TYPES.includes(item.document_type)
      ? educations.map((e) => ({ value: e.id, label: `${e.degree}, ${e.institution}` }))
      : [];
  const isEducation = EDUCATION_TYPES.includes(item.document_type);
  const relatedName = (d: CandidateDocument) =>
    employments.find((e) => e.id === d.employment_id)?.employer_name ??
    educations.find((e) => e.id === d.education_id)?.degree;

  return (
    <li aria-labelledby={headingId} className="flex flex-col gap-3 p-4">
      <div className="flex flex-wrap items-center gap-2">
        <h3 id={headingId} className="text-body font-semibold text-ink">
          {item.label}
        </h3>
        <StatusBadge tone={item.required ? 'incomplete' : 'neutral'} label={item.required ? 'Required' : 'Optional'} />
        {documents.length > 0 && (
          <StatusBadge tone="ok" label={documents.length === 1 ? 'Uploaded' : `${documents.length} uploaded`} />
        )}
      </div>

      {documents.length > 0 && (
        <ul aria-label={`${item.label} files`} className="flex flex-col gap-2">
          {documents.map((d) => (
            <li key={d.id} className="flex flex-wrap items-center gap-3 rounded-md border border-border p-3">
              <FileText aria-hidden="true" width={18} height={18} className="shrink-0 text-ink-secondary" />
              <div className="min-w-0 flex-1">
                <p className="truncate text-body text-ink">{d.current_version.original_filename}</p>
                <p className="text-meta text-ink-secondary">
                  {formatBytes(d.current_version.size_bytes)} · Version {d.current_version.version_no} · Uploaded{' '}
                  {formatDateTime(d.current_version.uploaded_at)}
                  {relatedName(d) ? ` · ${relatedName(d)}` : ''}
                </p>
              </div>
              <FilePickButton
                label={`Replace ${d.current_version.original_filename}`}
                maxBytes={maxBytes}
                loading={replace.isPending && replace.variables?.documentId === d.id}
                onFile={(file) => replace.mutate({ documentId: d.id, file })}
              />
              <Button
                variant="ghost"
                aria-label={`Remove ${d.current_version.original_filename}`}
                loading={remove.isPending && remove.variables === d.id}
                onClick={() => remove.mutate(d.id)}
              >
                <Trash2 aria-hidden="true" width={16} height={16} />
                Remove
              </Button>
            </li>
          ))}
        </ul>
      )}

      <div className="flex flex-wrap items-end gap-3">
        {linkOptions.length > 0 && (
          <Select
            label={isEducation ? 'Related qualification' : 'Related employer'}
            placeholder="Not specified"
            value={link}
            onChange={(e) => setLink(e.target.value)}
            options={linkOptions}
            className="min-w-[14rem]"
          />
        )}
        <FilePickButton
          label={documents.length ? `Add another ${item.label.toLowerCase()}` : `Upload ${item.label.toLowerCase()}`}
          variant={item.required && documents.length === 0 ? 'primary' : 'secondary'}
          maxBytes={maxBytes}
          loading={upload.isPending}
          onFile={(file) =>
            upload.mutate({
              documentType: item.document_type,
              file,
              employmentId: !isEducation && link ? link : undefined,
              educationId: isEducation && link ? link : undefined,
            })
          }
        />
      </div>
      {error && <Alert tone="error">{problemMessage(error, 'The file could not be uploaded. Please try again.')}</Alert>}
    </li>
  );
}

export function DocumentsStep({ overview, onNext }: { overview: Overview; onNext: () => void }) {
  const docs = useDocuments();
  const employments = useEmployments();
  const educations = useEducations();
  if (docs.isPending || employments.isPending || educations.isPending) return <LoadingState label="Loading your documents" />;
  if (docs.isError || employments.isError || educations.isError)
    return <ErrorState onRetry={() => void Promise.all([docs.refetch(), employments.refetch(), educations.refetch()])} />;

  const required = overview.checklist.filter((c) => c.required);
  const optional = overview.checklist.filter((c) => !c.required);
  const missing = required.filter((c) => c.uploaded_count === 0);
  const row = (item: ChecklistItem) => (
    <DocumentRow
      key={item.document_type}
      item={item}
      documents={docs.data.filter((d) => d.document_type === item.document_type)}
      employments={employments.data}
      educations={educations.data}
      maxBytes={overview.max_upload_bytes}
    />
  );

  return (
    <div className="flex flex-col gap-6">
      <Card title="Required documents" description={`Upload a clear, complete copy of each. ${FILE_HINT(overview.max_upload_bytes)}`}>
        <ul aria-label="Required documents" className="-mx-4 flex flex-col divide-y divide-border">
          {required.map(row)}
        </ul>
      </Card>
      <Card title="Other documents (optional)" description="Add anything else that supports the information you gave.">
        <ul aria-label="Optional documents" className="-mx-4 flex flex-col divide-y divide-border">
          {optional.map(row)}
        </ul>
      </Card>
      <div className="flex flex-wrap items-center gap-3">
        <Button disabled={missing.length > 0} onClick={onNext}>
          Continue to review
        </Button>
        {missing.length > 0 && (
          <p className="text-meta text-ink-secondary">Still needed: {missing.map((m) => m.label).join(', ')}</p>
        )}
      </div>
    </div>
  );
}

export function SubmitStep({ overview }: { overview: Overview }) {
  const submit = useCandidateAction(() => candidateApi.submit());
  const required = overview.checklist.filter((c) => c.required);
  const ready = required.every((c) => c.uploaded_count > 0) && overview.profile_complete;
  const rows: Array<[string, boolean, string]> = [
    ['Personal information', overview.profile_complete, overview.profile_complete ? 'Provided' : 'Missing'],
    ['Employment history', !overview.requires_employment || overview.employment_count > 0, `${overview.employment_count} employer(s)`],
    ['Education history', !overview.requires_education || overview.education_count > 0, `${overview.education_count} qualification(s)`],
    ...required.map((c): [string, boolean, string] => [c.label, c.uploaded_count > 0, c.uploaded_count > 0 ? 'Uploaded' : 'Missing']),
  ];
  return (
    <Card title="Review and submit" description="Check that everything is complete before you submit.">
      <ul aria-label="Submission checklist" className="flex flex-col gap-2">
        {rows.map(([label, ok, note]) => (
          <li key={label} className="flex items-center gap-2 text-body text-ink">
            {ok ? (
              <CheckCircle2 aria-hidden="true" width={18} height={18} className="text-status-ok" />
            ) : (
              <Circle aria-hidden="true" width={18} height={18} className="text-ink-secondary" />
            )}
            <span className="font-semibold">{label}</span>
            <span className="text-ink-secondary">- {note}</span>
          </li>
        ))}
      </ul>
      <Alert tone="info" className="mt-4" title="What happens next">
        After you submit, you cannot change your answers or documents. Your information is read and compared as a
        preliminary review, and trained people at {overview.organization_name} review the results. It is not a
        hiring decision.
      </Alert>
      {submit.isError && <Alert tone="error" className="mt-4">{problemMessage(submit.error)}</Alert>}
      <div className="mt-4">
        <Button disabled={!ready} loading={submit.isPending} onClick={() => submit.mutate()}>
          Submit for preliminary review
        </Button>
      </div>
    </Card>
  );
}
