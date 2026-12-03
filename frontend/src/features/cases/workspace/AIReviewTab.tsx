import { useQueries } from '@tanstack/react-query';
import { Sparkles } from 'lucide-react';
import { useState } from 'react';
import { AIBadge, Alert, Button, DetailList, EmptyState, ErrorState, LoadingState } from '../../../design-system';
import { apiFetch } from '../../../lib/api';
import { formatDateTime } from '../../../lib/format';
import { problemMessage } from '../../../lib/problems';
import { useGenerateExplanations, usePreliminaryReview, type Discrepancy, type Explanation } from '../../discrepancies/api';
import { ExplanationBlock } from '../../discrepancies/DiscrepancyList';
import { CODE_LABELS } from '../../discrepancies/presentation';
import { useCaseIntelligence, type DocumentAnalysisDetail } from '../../review/api';
import { DocumentIntelligenceCard } from '../../review/DocumentIntelligenceCard';
import { AiAnalysisCard } from '../../agents/AiAnalysisCard';
import type { CaseDetail } from '../api';
import { Block, Stats, TabSkeleton } from './shared';
import type { WorkspaceTab } from './tabs';

const MISSING = new Set(['MISSING_DOCUMENT', 'MISSING_FIELD']);
const UAN = new Set(['UAN_EMPLOYER_MISMATCH', 'UAN_PERIOD_MISMATCH']);

const GROUPS: Array<{ title: string; test: (d: Discrepancy) => boolean }> = [
  { title: 'Employment inconsistencies', test: (d) => d.subject_type === 'EMPLOYMENT' && !UAN.has(d.code) && !MISSING.has(d.code) },
  { title: 'Education inconsistencies', test: (d) => d.subject_type === 'EDUCATION' && !MISSING.has(d.code) },
  { title: 'UAN evidence inconsistencies', test: (d) => UAN.has(d.code) },
  { title: 'Missing information', test: (d) => MISSING.has(d.code) },
];

/** Technical details of the models used. Loaded only when the analyst opens this section. */
function DocumentModels({ caseId, documentIds }: { caseId: string; documentIds: string[] }) {
  const results = useQueries({
    queries: documentIds.map((id) => ({
      queryKey: ['cases', 'analysis', caseId, id],
      queryFn: ({ signal }: { signal: AbortSignal }) =>
        apiFetch<DocumentAnalysisDetail>(`/cases/${caseId}/documents/${id}/analysis`, { signal }),
    })),
  });
  if (results.some((r) => r.isPending)) return <LoadingState compact label="Loading model details" />;
  return (
    <ul className="flex flex-col gap-2">
      {results.map((r, i) =>
        r.data?.analysis ? (
          <li key={documentIds[i]} className="rounded-md border border-border bg-card px-3 py-2 text-meta text-ink">
            <span className="font-semibold">{r.data.document.label}</span> · provider {r.data.analysis.provider} · model{' '}
            {r.data.analysis.model_id} · OCR {r.data.analysis.ocr_engine} ({r.data.analysis.ocr_status.toLowerCase()}) · prompts{' '}
            {Object.values(r.data.analysis.prompt_versions).join(', ') || '-'} · analysed {formatDateTime(r.data.analysis.created_at)}
          </li>
        ) : (
          <li key={documentIds[i]} className="text-meta text-ink-secondary">
            Details unavailable for one document.
          </li>
        ),
      )}
    </ul>
  );
}

/** Dedicated AI workspace for analysts (shown to roles with reviews:read). */
export default function AIReviewTab({ c, go }: { c: CaseDetail; go: (tab: WorkspaceTab) => void }) {
  const intel = useCaseIntelligence(c.id, c.submitted_at !== null);
  const q = usePreliminaryReview(c.id, c.submitted_at !== null);
  const explain = useGenerateExplanations(c.id);
  const [showModels, setShowModels] = useState(false);

  if (!c.submitted_at)
    return <Block title="AI Review"><EmptyState title="Nothing analysed yet" description="The candidate has not submitted their documents." /></Block>;
  if (intel.isPending || q.isPending) return <TabSkeleton label="Loading the AI review" />;
  if (intel.isError) return <ErrorState description={problemMessage(intel.error)} onRetry={() => void intel.refetch()} />;
  if (q.isError) return <ErrorState description={problemMessage(q.error)} onRetry={() => void q.refetch()} />;

  const docs = intel.data.documents;
  const run = q.data.run;
  const review = q.data.review;
  const processed = docs.filter((d) => d.analysis_id).length;
  const reviewed = docs.filter((d) => d.analysis_id && d.fields_total > 0 && d.fields_reviewed >= d.fields_total).length;
  const mismatched = docs.filter((d) => d.type_mismatch).length;
  const lowConfidence = run?.discrepancies.filter((d) => d.code === 'LOW_EXTRACTION_CONFIDENCE') ?? [];
  const explanations: Explanation[] = [
    ...Object.values(review?.section_explanations ?? {}),
    ...(review?.discrepancies.map((r) => r.explanation).filter((e): e is Explanation => e !== null) ?? []),
  ];
  const models = [...new Set(explanations.filter((e) => e.source === 'AI').map((e) => `${e.provider}:${e.model_id} (${e.prompt_version})`))];

  return (
    <div className="flex flex-col gap-4">
      <Alert tone="ai" title="AI ASSISTED · PRELIMINARY REVIEW">
        AI reads the candidate&rsquo;s documents and words explanations. Differences are found by fixed comparison rules, and
        every value and decision is reviewed by people. This is not authoritative verification.
      </Alert>

      <AiAnalysisCard caseId={c.id} go={go} />

      <Block title="Processing summary" description="Classification, text reading (OCR) and field extraction across the case documents." tone="ai">
        <Stats
          label="Document intelligence summary"
          items={[
            { label: 'Documents processed', value: processed },
            { label: 'Classification differs from upload', value: mismatched },
            { label: 'Extraction fully reviewed', value: reviewed },
            { label: 'Low-confidence findings', value: lowConfidence.length },
          ]}
        />
      </Block>

      <DocumentIntelligenceCard caseId={c.id} enabled />

      <Block title="Findings" description="Detected by the fixed comparison rules from human-reviewed values (not decided by AI).">
        {!run ? (
          <p className="text-body text-ink-secondary">The comparison has not run yet.</p>
        ) : (
          <div className="grid gap-4 md:grid-cols-2">
            {GROUPS.map((g) => {
              const items = run.discrepancies.filter(g.test);
              return (
                <div key={g.title}>
                  <h3 className="text-button text-ink">
                    {g.title} ({items.length})
                  </h3>
                  {items.length === 0 ? (
                    <p className="text-body text-ink-secondary">None.</p>
                  ) : (
                    <ul className="mt-1 list-inside list-disc text-body text-ink">
                      {items.map((d) => (
                        <li key={d.id}>{CODE_LABELS[d.code] ?? d.title}: {d.title}</li>
                      ))}
                    </ul>
                  )}
                </div>
              );
            })}
          </div>
        )}
      </Block>

      <Block
        title="AI explanation"
        description="Neutral wording of what differs. Every item still requires human review."
        actions={
          review?.can_act && run && run.discrepancies.length > 0 && (
            <Button variant="secondary" loading={explain.isPending} onClick={() => explain.mutate()}>
              <Sparkles aria-hidden="true" width={16} height={16} />
              Explain discrepancies with AI
            </Button>
          )
        }
      >
        {explain.isSuccess && (
          <Alert tone="ai" className="mb-3">
            {explain.data.generated} explanation(s) written.
            {explain.data.template_fallbacks > 0 && ` ${explain.data.template_fallbacks} used standard wording because the AI output was unavailable or not accepted.`}
          </Alert>
        )}
        {explain.isError && <Alert tone="error" className="mb-3">{problemMessage(explain.error)}</Alert>}
        {run && review && Object.keys(review.section_explanations).length > 0 ? (
          <div className="flex flex-col gap-3">
            {run.sections.map((s) => {
              const e = review.section_explanations[s.key];
              return e ? <ExplanationBlock key={s.key} explanation={e} label={s.title} /> : null;
            })}
          </div>
        ) : (
          <p className="text-body text-ink-secondary">No AI explanations have been generated for this case yet.</p>
        )}
      </Block>

      <Block title="AI metadata" description="Technical details for reviewers." actions={<AIBadge />}>
        <DetailList
          items={[
            ['Explanation model', models.length ? models.join('; ') : 'No AI explanations yet'],
            ['Comparison rules version', run ? run.ruleset_version : '-'],
            ['Comparison run', run ? `Run ${run.run_no} · ${formatDateTime(run.created_at)}` : '-'],
            ['Processing time', 'Not recorded per case (see audit log for AI events)'],
          ]}
        />
        <div className="mt-3">
          {showModels ? (
            <DocumentModels caseId={c.id} documentIds={docs.filter((d) => d.analysis_id).map((d) => d.document_id)} />
          ) : (
            <Button variant="ghost" onClick={() => setShowModels(true)} disabled={processed === 0}>
              Show document model details
            </Button>
          )}
        </div>
      </Block>
    </div>
  );
}
