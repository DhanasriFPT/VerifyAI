import { FileText, MessageSquare } from 'lucide-react';
import { useState } from 'react';
import { Alert, Button, Card, ErrorState, LoadingState, Select, StatusBadge, Textarea } from '../../design-system';
import { formatDateTime } from '../../lib/format';
import { problemMessage } from '../../lib/problems';
import { EVIDENCE_LABELS } from '../cases/presentation';
import type { EvidenceType } from '../cases/api';
import { candidateApi, useCandidateAction, useClarifications, type Overview } from './api';
import { FILE_HINT, FilePickButton } from './shared';

const DOCUMENT_TYPES = Object.entries(EVIDENCE_LABELS).map(([value, label]) => ({ value, label }));

/** The organisation asked a question: read it, optionally add documents, then reply. */
export function ClarificationStep({ overview }: { overview: Overview }) {
  const q = useClarifications();
  const upload = useCandidateAction(candidateApi.uploadClarificationEvidence);
  const respond = useCandidateAction(candidateApi.respondToClarification);
  const [documentType, setDocumentType] = useState<string>('');
  const [response, setResponse] = useState('');
  const [touched, setTouched] = useState(false);

  if (q.isPending) return <LoadingState label="Loading the request" />;
  if (q.isError) return <ErrorState onRetry={() => void q.refetch()} />;
  const open = q.data.find((c) => c.can_respond);
  const earlier = q.data.filter((c) => c !== open);

  return (
    <div className="flex flex-col gap-6">
      {open ? (
        <>
          <Card title={`${overview.organization_name} has a question`} description={`Sent ${formatDateTime(open.created_at)}. This is a routine part of the review and is not a decision.`}>
            <div className="flex gap-3">
              <MessageSquare aria-hidden="true" width={20} height={20} className="mt-0.5 shrink-0 text-blue" />
              <p className="whitespace-pre-line text-body text-ink">{open.message}</p>
            </div>
          </Card>

          <Card title="Add documents (optional)" description={`If a document helps answer the question, add it here. ${FILE_HINT(overview.max_upload_bytes)}`}>
            <div className="flex flex-col gap-3">
              {open.attachments.length > 0 && (
                <ul aria-label="Documents you added" className="flex flex-col gap-1">
                  {open.attachments.map((a) => (
                    <li key={a.document_id} className="flex items-center gap-2 text-body text-ink">
                      <FileText aria-hidden="true" width={16} height={16} className="text-ink-secondary" />
                      {a.label}: {a.original_filename}
                    </li>
                  ))}
                </ul>
              )}
              <div className="flex flex-wrap items-end gap-3">
                <Select
                  label="Document type"
                  placeholder="Choose a type"
                  options={DOCUMENT_TYPES}
                  value={documentType}
                  onChange={(e) => setDocumentType(e.target.value)}
                />
                <FilePickButton
                  label="Add a document"
                  variant="secondary"
                  maxBytes={overview.max_upload_bytes}
                  disabled={!documentType}
                  loading={upload.isPending}
                  onFile={(file) => upload.mutate({ documentType: documentType as EvidenceType, file })}
                />
              </div>
              {upload.isError && <Alert tone="error">{problemMessage(upload.error, 'The file could not be uploaded. Please try again.')}</Alert>}
            </div>
          </Card>

          <Card title="Your response">
            <div className="flex flex-col gap-3">
              <Textarea
                label="Response"
                hint="Explain in your own words. You cannot change it after sending."
                value={response}
                onChange={(e) => setResponse(e.target.value)}
                required
                rows={5}
                error={touched && !response.trim() ? 'Enter your response.' : undefined}
              />
              {respond.isError && <Alert tone="error">{problemMessage(respond.error)}</Alert>}
              <div>
                <Button
                  loading={respond.isPending}
                  onClick={() => {
                    setTouched(true);
                    if (response.trim()) respond.mutate(response.trim());
                  }}
                >
                  Send response
                </Button>
              </div>
            </div>
          </Card>
        </>
      ) : (
        <Alert tone="info" title="Nothing to answer right now">
          There is no open question for you. {overview.organization_name} will contact you if anything else is needed.
        </Alert>
      )}
      {earlier.length > 0 && (
        <Card title="Earlier questions">
          <ol className="flex flex-col gap-3">
            {earlier.map((c) => (
              <li key={c.id} className="flex flex-col gap-1">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="text-meta text-ink-secondary">{formatDateTime(c.created_at)}</span>
                  <StatusBadge tone={c.status === 'RESPONDED' ? 'ok' : 'neutral'} label={c.status === 'RESPONDED' ? 'Answered' : 'Not answered'} />
                </div>
                <p className="whitespace-pre-line text-body text-ink">{c.message}</p>
                {c.response_text && <p className="whitespace-pre-line text-body text-ink-secondary">Your response: {c.response_text}</p>}
              </li>
            ))}
          </ol>
        </Card>
      )}
    </div>
  );
}
