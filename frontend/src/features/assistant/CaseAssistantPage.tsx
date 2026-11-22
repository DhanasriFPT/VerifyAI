import { FileText, ListChecks, MessageSquare, Send, Sparkles } from 'lucide-react';
import { useState } from 'react';
import { Link, useParams, useSearchParams } from 'react-router-dom';
import { AIBadge, Alert, Badge, Button, Card, EmptyState, ErrorState, LoadingState, PageHeader, Textarea } from '../../design-system';
import { formatDateTime } from '../../lib/format';
import { linkClass } from '../../lib/linkStyles';
import { problemMessage } from '../../lib/problems';
import { useCase } from '../cases/api';
import { EXAMPLE_QUESTIONS, useAsk, useAssistantHistory, type AssistantAnswer, type EvidenceCitation } from './api';

function citationHref(caseId: string, e: EvidenceCitation): string | null {
  if (e.document_id) return `/cases/${caseId}/documents/${e.document_id}/review`;
  if (e.discrepancy_id || e.kind === 'VERIFICATION') return `/cases/${caseId}/preliminary-review`;
  if (e.kind === 'REQUIREMENT' || e.kind === 'CLARIFICATION') return `/cases/${caseId}/preliminary-review`;
  return null;
}

function Citation({ caseId, e }: { caseId: string; e: EvidenceCitation }) {
  const href = citationHref(caseId, e);
  const Icon = e.kind === 'FIELD' || e.kind === 'DOCUMENT' || e.kind === 'EVIDENCE' ? FileText : ListChecks;
  const body = (
    <>
      <Icon aria-hidden="true" width={12} height={12} className="mr-1 inline" />[{e.id}] {e.label}
    </>
  );
  return href ? (
    <Link to={href} className={`${linkClass} text-meta`}>
      {body}
    </Link>
  ) : (
    <span className="text-meta text-ink-secondary">{body}</span>
  );
}

function Answer({ caseId, a }: { caseId: string; a: AssistantAnswer }) {
  return (
    <article aria-label={`Answer: ${a.question}`} className="flex flex-col gap-2 rounded-lg border border-border bg-card p-4">
      <p className="flex items-start gap-2 text-body font-semibold text-ink">
        <MessageSquare aria-hidden="true" width={16} height={16} className="mt-0.5 shrink-0 text-blue" />
        {a.question}
      </p>
      <div className="rounded-md border border-ai-border bg-ai-bg p-3">
        <div className="mb-2 flex flex-wrap items-center gap-2 text-meta text-ink-secondary">
          {a.generated_by === 'AI' ? <AIBadge label="AI-generated, evidence-cited" /> : <Badge>{a.generated_by === 'TEMPLATE' ? 'Standard wording' : 'No AI used'}</Badge>}
          <span>
            {a.asked_by_name ?? 'Analyst'} · {formatDateTime(a.created_at)}
            {a.generated_by !== 'NONE' && ` · ${a.model} · ${a.prompt_version}`}
          </span>
        </div>
        {a.status === 'REFUSED' && (
          <Alert tone="info" title="Not something VerifyAI answers">
            {a.message}
          </Alert>
        )}
        {a.status === 'NO_EVIDENCE' && <p className="text-body text-ink">{a.message}</p>}
        {a.status === 'ANSWERED' && (
          <>
            <p className="text-body text-ink">{a.message}</p>
            <ol aria-label="Claims with evidence" className="mt-2 flex flex-col gap-2">
              {a.claims.map((c, i) => (
                <li key={i} className="text-body text-ink">
                  <p>{c.text}</p>
                  <p className="mt-0.5 flex flex-wrap gap-x-3 gap-y-1">
                    <span className="sr-only">Evidence:</span>
                    {c.evidence.map((e) => (
                      <Citation key={e.id} caseId={caseId} e={e} />
                    ))}
                  </p>
                </li>
              ))}
            </ol>
          </>
        )}
        {a.dropped_claims > 0 && (
          <p className="mt-2 text-meta text-ink-secondary">
            {a.dropped_claims} statement(s) were not shown because they were not supported by cited evidence or used wording outside VerifyAI&apos;s
            neutral language policy.
          </p>
        )}
      </div>
    </article>
  );
}

/** Case-scoped assistant: answers only from this case's evidence; every claim cites evidence. */
export function CaseAssistantPage() {
  const { caseId = '' } = useParams();
  const [params] = useSearchParams();
  const discrepancyId = params.get('discrepancy') ?? undefined;
  const c = useCase(caseId);
  const history = useAssistantHistory(caseId);
  const ask = useAsk(caseId);
  const [question, setQuestion] = useState(discrepancyId ? 'What evidence supports this discrepancy?' : '');
  const [touched, setTouched] = useState(false);
  const examples = discrepancyId ? ['What evidence supports this discrepancy?', ...EXAMPLE_QUESTIONS] : EXAMPLE_QUESTIONS;

  const send = (q: string) => {
    setTouched(true);
    const text = q.trim();
    if (text.length < 3) return;
    ask.mutate({ question: text, discrepancyId: text === 'What evidence supports this discrepancy?' ? discrepancyId : undefined }, { onSuccess: () => setQuestion('') });
  };

  return (
    <>
      <PageHeader
        title="Case assistant"
        description={c.data ? `${c.data.case_reference} · ${c.data.candidate.full_name}` : undefined}
        actions={
          <Link to={`/cases/${caseId}`} className={linkClass}>
            Back to case
          </Link>
        }
      />
      <div className="flex flex-col gap-6">
        <Alert tone="ai" title="Evidence-grounded, preliminary answers">
          Answers use only this case&apos;s candidate-provided information and submitted evidence. Every statement cites the evidence it is based on.
          If the evidence does not answer the question you will see &ldquo;The requested evidence is not available.&rdquo; The assistant does not make
          hiring recommendations.
        </Alert>
        <Card title="Ask about this case">
          <form
            className="flex flex-col gap-3"
            onSubmit={(e) => {
              e.preventDefault();
              send(question);
            }}
          >
            <div aria-label="Example questions" role="group" className="flex flex-wrap gap-2">
              {examples.map((q) => (
                <Button key={q} type="button" variant="secondary" className="h-auto py-1.5 text-meta" disabled={ask.isPending} onClick={() => send(q)}>
                  <Sparkles aria-hidden="true" width={14} height={14} />
                  {q}
                </Button>
              ))}
            </div>
            <Textarea
              label="Your question"
              rows={2}
              maxLength={500}
              value={question}
              onChange={(e) => setQuestion(e.target.value)}
              error={touched && question.trim().length > 0 && question.trim().length < 3 ? 'Ask a longer question.' : undefined}
            />
            {ask.isError && <Alert tone="error">{problemMessage(ask.error)}</Alert>}
            <div>
              <Button type="submit" loading={ask.isPending}>
                <Send aria-hidden="true" width={16} height={16} />
                Ask
              </Button>
            </div>
          </form>
        </Card>
        <section aria-labelledby="answers-heading" className="flex flex-col gap-3">
          <h2 id="answers-heading" className="text-card-title text-ink">
            Answers
          </h2>
          {history.isPending && <LoadingState compact label="Loading answers" />}
          {history.isError && <ErrorState description={problemMessage(history.error)} onRetry={() => void history.refetch()} />}
          {history.isSuccess &&
            (history.data.length === 0 ? (
              <EmptyState title="No questions yet" description="Choose an example question or type your own." />
            ) : (
              history.data.map((a) => <Answer key={a.id} caseId={caseId} a={a} />)
            ))}
        </section>
      </div>
    </>
  );
}
