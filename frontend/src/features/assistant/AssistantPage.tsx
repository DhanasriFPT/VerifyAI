import { Search } from 'lucide-react';
import { useState } from 'react';
import { Link } from 'react-router-dom';
import { Alert, Button, Card, EmptyState, ErrorState, LoadingState, OutcomeBadge, PageHeader } from '../../design-system';
import { linkClass } from '../../lib/linkStyles';
import { useMe } from '../auth/useAuth';
import { useCases } from '../cases/api';
import { CaseStatusBadge } from '../cases/CaseStatusBadge';
import type { CaseStatus } from '../cases/caseStatus';
import type { PreliminaryOutcome } from '../../design-system';

interface Row {
  id: string;
  case_reference: string;
  candidate_name: string;
  status: CaseStatus;
  preliminary_outcome: PreliminaryOutcome | null;
  analyst_id: string | null;
}

/**
 * The assistant is always case-scoped: pick a case. Analysts see the cases assigned to them;
 * administrators any case in their organisation. The server enforces the same rule.
 */
export function AssistantPage() {
  const me = useMe().data;
  const isAdmin = !!me?.roles.includes('ADMIN');
  const [query, setQuery] = useState('');
  const [q, setQ] = useState('');
  const cases = useCases({ q: q || undefined });
  const rows: Row[] = (cases.data?.items ?? [])
    .map((c) => ({
      id: c.id,
      case_reference: c.case_reference,
      candidate_name: c.candidate_name,
      status: c.status,
      preliminary_outcome: c.preliminary_outcome,
      analyst_id: c.assigned_analyst?.id ?? null,
    }))
    .filter((c) => isAdmin || c.analyst_id === me?.user.id)
    .filter((c) => c.status !== 'CANCELLED');

  return (
    <>
      <PageHeader title="AI Assistant" description="Ask questions about one case at a time. Answers are grounded in that case's evidence." />
      <div className="flex flex-col gap-6">
        <Alert tone="ai" title="Case-scoped and evidence-grounded">
          The assistant only reads the evidence of the case you open, and only for cases assigned to you (or any case for administrators).
          It does not make hiring recommendations.
        </Alert>
        <Card title="Choose a case">
          <form
            role="search"
            className="mb-4 flex flex-wrap items-center gap-2"
            onSubmit={(e) => {
              e.preventDefault();
              setQ(query.trim());
            }}
          >
            <label htmlFor="assistant-case-search" className="sr-only">
              Search your cases
            </label>
            <input
              id="assistant-case-search"
              type="search"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Case ID or candidate name"
              className="focus-ring h-10 w-72 max-w-full rounded-md border border-border-input bg-card px-3 text-body"
            />
            <Button type="submit" variant="secondary">
              <Search aria-hidden="true" width={16} height={16} />
              Search
            </Button>
          </form>
          {cases.isPending && <LoadingState compact label="Loading your cases" />}
          {cases.isError && <ErrorState onRetry={() => void cases.refetch()} />}
          {cases.isSuccess &&
            (rows.length === 0 ? (
              <EmptyState title="No cases to ask about" description="Cases assigned to you appear here." />
            ) : (
              <ul aria-label="Cases you can ask about" className="flex flex-col divide-y divide-border">
                {rows.map((c) => (
                  <li key={c.id} className="flex flex-wrap items-center justify-between gap-2 py-2">
                    <div>
                      <Link to={`/cases/${c.id}/assistant`} className={linkClass}>
                        Ask about {c.case_reference}
                      </Link>
                      <p className="text-meta text-ink-secondary">{c.candidate_name}</p>
                    </div>
                    <div className="flex flex-wrap gap-2">
                      <CaseStatusBadge status={c.status} />
                      <OutcomeBadge outcome={c.preliminary_outcome} />
                    </div>
                  </li>
                ))}
              </ul>
            ))}
        </Card>
      </div>
    </>
  );
}
