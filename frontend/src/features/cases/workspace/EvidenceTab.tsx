import { RefreshCw } from 'lucide-react';
import { useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  Alert,
  Button,
  DetailList,
  Drawer,
  EmptyState,
  ErrorState,
  LoadingState,
  OutcomeBadge,
  StatusBadge,
  confidenceLabel,
} from '../../../design-system';
import { formatDateTime } from '../../../lib/format';
import { linkClass } from '../../../lib/linkStyles';
import { problemMessage } from '../../../lib/problems';
import { hasPermission, useMe } from '../../auth/useAuth';
import {
  useComparisonCommand,
  usePreliminaryReview,
  type MatrixCell,
  type MatrixColumn,
  type MatrixRow,
  type MatrixSection,
} from '../../discrepancies/api';
import { CompleteReviewButton } from '../../discrepancies/CompleteReviewButton';
import { ExplanationBlock } from '../../discrepancies/DiscrepancyList';
import { EvidenceChecks, EvidenceViewToggle, type EvidenceView } from '../../discrepancies/EvidenceChecks';
import { EvidenceMatrix } from '../../discrepancies/EvidenceMatrix';
import { CELL_MATCH, REVIEW_STATUS_NOTE } from '../../discrepancies/presentation';
import { CLASS_LABELS, useDocumentAnalysis } from '../../review/api';
import type { CaseDetail } from '../api';
import { Block, FilterBar, TabSkeleton } from './shared';

type MatrixFilter = 'all' | 'match' | 'review' | 'missing' | 'low';

const FILTERS: Array<{ value: MatrixFilter; label: string; test: (r: MatrixRow) => boolean }> = [
  { value: 'all', label: 'All Fields', test: () => true },
  { value: 'match', label: 'Matches', test: (r) => r.result === 'NO_MISMATCH_DETECTED' },
  { value: 'review', label: 'Review Required', test: (r) => r.result === 'REVIEW_REQUIRED' },
  { value: 'missing', label: 'Missing', test: (r) => r.result === 'INCOMPLETE' || r.cells.some((c) => c.match === 'MISSING') },
  { value: 'low', label: 'Low Confidence', test: (r) => r.codes.includes('LOW_EXTRACTION_CONFIDENCE') },
];

interface Source {
  cell: MatrixCell;
  row: MatrixRow;
  column: MatrixColumn;
}

/** Where a matrix value came from, without leaving the matrix. Loads the analysis on demand. */
function SourceDrawer({ caseId, source, onClose }: { caseId: string; source: Source; onClose: () => void }) {
  const me = useMe().data;
  const canOpen = hasPermission(me, 'documents:read');
  const analysis = useDocumentAnalysis(canOpen ? caseId : undefined, source.cell.document_id ?? undefined);
  const field = analysis.data?.fields.find((f) => f.id === source.cell.field_id);
  const marker = CELL_MATCH[source.cell.match];
  const docType = source.column.document_type;
  return (
    <Drawer
      open
      onOpenChange={(o) => !o && onClose()}
      size="lg"
      title={`Source: ${source.row.label}`}
      description={`${source.column.label} · value used in the evidence matrix`}
    >
      <div className="flex flex-col gap-4">
        <DetailList
          items={[
            ['Document', analysis.data?.document.original_filename ?? source.column.label],
            ['Document type', docType ? (CLASS_LABELS[docType as keyof typeof CLASS_LABELS] ?? docType) : '-'],
            ['Page', field?.page != null ? String(field.page) : '-'],
            ['Value in matrix', source.cell.value ?? 'Not available'],
            ['Extracted value (original AI reading)', field ? (field.value ?? 'Not found') : '-'],
            ['Confidence', field ? `${Math.round(field.confidence * 100)}% (${confidenceLabel(field.confidence)})` : '-'],
            ['Comparison', marker ? <StatusBadge tone={marker.tone} label={marker.label} /> : '-'],
            [
              'Human review',
              source.cell.review_status ? (REVIEW_STATUS_NOTE[source.cell.review_status] ?? source.cell.review_status.toLowerCase()) : '-',
            ],
          ]}
        />
        {analysis.isPending && canOpen && <LoadingState compact label="Loading the source" />}
        {analysis.isError && <ErrorState description={problemMessage(analysis.error)} onRetry={() => void analysis.refetch()} />}
        {field?.evidence_text ? (
          <figure className="rounded-md border border-border bg-canvas px-3 py-2">
            <figcaption className="text-meta text-ink-secondary">Evidence snippet{field.page != null && ` (page ${field.page})`}</figcaption>
            <blockquote className="mt-1 whitespace-pre-line font-mono text-meta text-ink">{field.evidence_text}</blockquote>
          </figure>
        ) : (
          analysis.isSuccess && <p className="text-body text-ink-secondary">No source text was recorded for this value.</p>
        )}
        {canOpen && source.cell.document_id && (
          <Link to={`/cases/${caseId}/documents/${source.cell.document_id}/review`} className={linkClass}>
            Open the full extraction review for this document
          </Link>
        )}
      </div>
    </Drawer>
  );
}

function filterSection(section: MatrixSection, test: (r: MatrixRow) => boolean): MatrixSection {
  return { ...section, rows: section.rows.filter(test) };
}

export default function EvidenceTab({ c }: { c: CaseDetail }) {
  const q = usePreliminaryReview(c.id, c.submitted_at !== null);
  const rerun = useComparisonCommand(c.id, 'rerun');
  const [filter, setFilter] = useState<MatrixFilter>('all');
  const [source, setSource] = useState<Source | null>(null);
  const [view, setView] = useState<EvidenceView>('table');
  const run = q.data?.run;
  const counts = useMemo(() => {
    const rows = run?.sections.flatMap((s) => s.rows) ?? [];
    return Object.fromEntries(FILTERS.map((f) => [f.value, rows.filter(f.test).length])) as Record<MatrixFilter, number>;
  }, [run]);

  if (!c.submitted_at) return <Block title="Evidence Matrix"><EmptyState title="Nothing to compare yet" description="The candidate has not submitted their information and documents." /></Block>;
  if (q.isPending) return <TabSkeleton label="Loading the evidence matrix" />;
  if (q.isError) return <ErrorState description={problemMessage(q.error)} onRetry={() => void q.refetch()} />;

  if (!run)
    return (
      <Block title="Evidence Matrix">
        <EmptyState
          title="The comparison has not run yet"
          description={
            q.data.pending_values > 0
              ? `${q.data.pending_values} extracted value(s) still need a review decision before the comparison can run.`
              : 'Every extracted value has a review decision. Complete extraction review to run the comparison.'
          }
        />
        {q.data.can_complete_extraction_review && (
          <div className="flex justify-center">
            <CompleteReviewButton caseId={c.id} pendingValues={q.data.pending_values} />
          </div>
        )}
      </Block>
    );

  const test = FILTERS.find((f) => f.value === filter)?.test ?? (() => true);
  const sections = run.sections.map((s) => filterSection(s, test)).filter((s) => s.rows.length > 0);

  return (
    <div className="flex flex-col gap-4">
      <Block
        title="Evidence Matrix"
        description="Candidate-declared values compared with reviewed document values by fixed, versioned rules. No AI is used for this comparison."
        actions={
          q.data.can_rerun && (
            <Button variant="secondary" loading={rerun.isPending} onClick={() => rerun.mutate()}>
              <RefreshCw aria-hidden="true" width={16} height={16} />
              Run comparison again
            </Button>
          )
        }
      >
        <div className="flex flex-wrap items-center gap-3">
          <span className="text-body text-ink">Comparison result:</span>
          <OutcomeBadge outcome={run.outcome} />
          <span className="text-meta text-ink-secondary">
            Run {run.run_no} · {formatDateTime(run.created_at)} · Rules {run.ruleset_version}
          </span>
        </div>
        <p className="mt-2 text-meta text-ink-secondary">
          &ldquo;Possible match&rdquo; means the values are the same only after an approved normalisation (for example
          &ldquo;Private Limited&rdquo; and &ldquo;Pvt Ltd&rdquo;). Any other difference is marked for review.
        </p>
        {rerun.isError && <Alert tone="error" className="mt-2">{problemMessage(rerun.error)}</Alert>}
      </Block>

      <EvidenceViewToggle value={view} onChange={setView} />
      <FilterBar
        label="Filter evidence fields"
        value={filter}
        onChange={setFilter}
        options={FILTERS.map((f) => ({ value: f.value, label: f.label, count: counts[f.value] }))}
      />

      {sections.length === 0 ? (
        <Block title="No matching fields">
          <EmptyState title="No fields match this filter" />
        </Block>
      ) : (
        sections.map((s) => {
          const summary = q.data.review?.section_explanations[s.key];
          return (
            <section key={s.key} aria-label={s.title} className="flex flex-col gap-2 rounded-lg border border-border bg-card p-4 shadow-card">
              <h2 className="text-card-title text-ink">{s.title}</h2>
              {summary && <ExplanationBlock explanation={summary} label="Summary of this section" />}
              {view === 'checks' ? (
                <EvidenceChecks section={s} />
              ) : (
                <EvidenceMatrix caseId={c.id} section={s} linkDocuments={false} onViewSource={(cell, row, column) => setSource({ cell, row, column })} />
              )}
            </section>
          );
        })
      )}

      {source && <SourceDrawer caseId={c.id} source={source} onClose={() => setSource(null)} />}
    </div>
  );
}
