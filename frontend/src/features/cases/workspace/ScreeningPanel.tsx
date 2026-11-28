import { History, Image as ImageIcon, RefreshCw, ShieldAlert } from 'lucide-react';
import { useState } from 'react';
import { Alert, Button, Drawer, EmptyState, ErrorState, LoadingState, StatusBadge, useToast } from '../../../design-system';
import { formatDateTime } from '../../../lib/format';
import { problemMessage } from '../../../lib/problems';
import { checkOf, useRerunScreening, useScreeningHistory, type DocumentScreening, type ScreeningArtifact, type ScreeningCheck, type ScreeningFinding } from '../screeningApi';
import { checkResultText, evidenceText, PROVIDER_LABEL, RESULT, SEVERITY, TRIGGER_LABEL } from '../screeningPresentation';

function FindingCard({ f }: { f: ScreeningFinding }) {
  const sev = SEVERITY[f.severity];
  const evidence = Object.entries(f.evidence);
  return (
    <details className="group rounded-md border border-border bg-card">
      <summary className="focus-ring flex cursor-pointer list-none flex-wrap items-center justify-between gap-2 rounded-md px-3 py-2">
        <span className="flex min-w-0 items-center gap-2">
          <StatusBadge tone={sev.tone} label={sev.label} />
          <span className="text-body font-semibold text-ink">{f.title}</span>
        </span>
        <span className="text-meta font-semibold text-blue group-open:hidden">Details</span>
        <span className="hidden text-meta font-semibold text-blue group-open:inline">Hide</span>
      </summary>
      <div className="flex flex-col gap-2 border-t border-border px-3 py-3 text-body">
        <p className="text-ink">{f.explanation}</p>
        <dl className="grid gap-x-4 gap-y-1 text-meta sm:grid-cols-[10rem_1fr]">
          {evidence.length > 0 && (
            <>
              <dt className="text-ink-secondary">Evidence</dt>
              <dd className="text-ink">
                {evidence.map(([k, v]) => (
                  <span key={k} className="block break-words">
                    {k.replace(/_/g, ' ')}: {evidenceText(v)}
                  </span>
                ))}
              </dd>
            </>
          )}
          <dt className="text-ink-secondary">How it was detected</dt>
          <dd className="text-ink">{f.method}</dd>
          <dt className="text-ink-secondary">Tool</dt>
          <dd className="text-ink">
            {f.tool} {f.tool_version !== '-' ? f.tool_version : ''}
          </dd>
          <dt className="text-ink-secondary">Page / region</dt>
          <dd className="text-ink">
            {f.page ? `Page ${f.page}` : 'Whole file'}
            {f.region ? ' (marked in the screening visuals)' : ''}
          </dd>
          <dt className="text-ink-secondary">Limitations</dt>
          <dd className="text-ink">{f.limitations}</dd>
          <dt className="text-ink-secondary">Recommended action</dt>
          <dd className="font-semibold text-ink">{f.recommended_action}</dd>
        </dl>
      </div>
    </details>
  );
}

const VISUAL_LABEL = 'Automated forensic-screening indicator. Human interpretation is required.';
const TEMPLATE_VISUAL_LABEL =
  'Reference-template comparison. Differences are for human review; they do not show that a document was altered.';
const VISUAL_KIND: Record<ScreeningArtifact['kind'], string> = {
  REGION_OVERLAY: 'Marked areas',
  ELA_HEATMAP: 'Error-level map (visual aid only, not a finding)',
  TEMPLATE_OVERLAY: 'Reference-template areas (green matching, amber different, grey not comparable)',
};
const visualLabel = (kind: ScreeningArtifact['kind']) => (kind === 'TEMPLATE_OVERLAY' ? TEMPLATE_VISUAL_LABEL : VISUAL_LABEL);

type ItemResult = { label: string; kind: string; result: 'MATCHING' | 'DIFFERENT' | 'UNSUPPORTED'; note: string };
const ITEM_RESULT: Record<ItemResult['result'], { label: string; tone: 'ok' | 'review' | 'neutral' }> = {
  MATCHING: { label: 'Matching', tone: 'ok' },
  DIFFERENT: { label: 'Different', tone: 'review' },
  UNSUPPORTED: { label: 'Not comparable', tone: 'neutral' },
};

/** Every compared item of a template comparison: matching, different and not comparable. */
function TemplateComparisonDetails({ check, label }: { check: ScreeningCheck; label: string }) {
  const facts = check.facts as { template?: { name: string; version_no: number }; regions?: ItemResult[]; labels?: ItemResult[]; fonts?: ItemResult | null };
  const items = [...(facts.regions ?? []), ...(facts.labels ?? []), ...(facts.fonts ? [facts.fonts] : [])];
  if (!facts.template || items.length === 0) return null;
  return (
    <details className="text-meta">
      <summary className="focus-ring cursor-pointer rounded-sm font-semibold text-blue">
        Reference-template comparison: {facts.template.name} (version {facts.template.version_no})
      </summary>
      <ul aria-label={`Template comparison for ${label}`} className="mt-2 flex flex-col gap-1">
        {items.map((i, n) => (
          <li key={`${i.label}-${n}`} className="flex flex-wrap items-center gap-2 text-ink">
            <StatusBadge tone={ITEM_RESULT[i.result].tone} label={ITEM_RESULT[i.result].label} />
            <span className="font-semibold">{i.label}</span>
            <span className="text-ink-secondary">{i.note}</span>
          </li>
        ))}
      </ul>
    </details>
  );
}

/** Overlay and heatmap images. Loaded only when a reviewer opens them; every view is audited. */
function ScreeningVisuals({ artifacts, label }: { artifacts: ScreeningArtifact[]; label: string }) {
  const [open, setOpen] = useState(false);
  return (
    <details className="text-meta" onToggle={(e) => setOpen((e.currentTarget as HTMLDetailsElement).open)}>
      <summary className="focus-ring flex cursor-pointer items-center gap-1 rounded-sm font-semibold text-blue">
        <ImageIcon aria-hidden="true" width={14} height={14} />
        Screening visuals ({artifacts.length})
      </summary>
      {open && (
        <div className="mt-2 flex flex-col gap-3">
          <Alert tone="info">The marks show where to look; they do not show that anything was changed. Human interpretation is required.</Alert>
          <ul aria-label={`Screening visuals for ${label}`} className="grid gap-3 md:grid-cols-2">
            {artifacts.map((a) => (
              <li key={a.id}>
                <figure className="overflow-hidden rounded-md border border-border bg-card">
                  <img
                    src={a.url}
                    alt={`${VISUAL_KIND[a.kind]}, page ${a.page} of ${label}. ${visualLabel(a.kind)}`}
                    className="block h-auto w-full bg-canvas"
                    loading="lazy"
                  />
                  <figcaption className="border-t border-border px-3 py-2 text-ink">
                    <span className="font-semibold">
                      {VISUAL_KIND[a.kind]} · page {a.page}
                    </span>
                    <span className="block text-ink-secondary">{visualLabel(a.kind)}</span>
                  </figcaption>
                </figure>
              </li>
            ))}
          </ul>
        </div>
      )}
    </details>
  );
}

function HistoryDrawer({ caseId, documentId, label, onClose }: { caseId: string; documentId: string; label: string; onClose: () => void }) {
  const history = useScreeningHistory(caseId, documentId);
  return (
    <Drawer open onOpenChange={(o) => !o && onClose()} title={`Screening history: ${label}`} description="Every run is kept. Earlier runs are never changed.">
      {history.isPending && <LoadingState compact label="Loading screening history" />}
      {history.isError && <ErrorState description={problemMessage(history.error)} onRetry={() => void history.refetch()} />}
      {history.data && (
        <ol aria-label={`Screening runs for ${label}`} className="flex flex-col gap-2">
          {history.data.map((r) => (
            <li key={r.id} className="rounded-md border border-border px-3 py-2">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <p className="text-body font-semibold text-ink">Run {r.run_no}</p>
                <StatusBadge tone={RESULT[r.overall_result].tone} label={RESULT[r.overall_result].label} />
              </div>
              <p className="text-meta text-ink-secondary">
                {formatDateTime(r.completed_at)} · {TRIGGER_LABEL[r.trigger] ?? r.trigger}
                {r.requested_by_name ? ` by ${r.requested_by_name}` : ''} · {r.findings.length} finding
                {r.findings.length === 1 ? '' : 's'} · rules {r.config_version}
              </p>
            </li>
          ))}
        </ol>
      )}
    </Drawer>
  );
}

/** Automated screening of one document: result, findings, checks run, re-run and history. */
export function ScreeningPanel({
  caseId,
  documentId,
  label,
  screening,
  canRerun,
}: {
  caseId: string;
  documentId: string;
  label: string;
  screening: DocumentScreening | undefined;
  canRerun: boolean;
}) {
  const rerun = useRerunScreening(caseId);
  const toast = useToast();
  const [historyOpen, setHistoryOpen] = useState(false);
  const run = screening?.latest ?? null;
  const findings = [...(run?.findings ?? [])].sort((a, b) => SEVERITY[b.severity].rank - SEVERITY[a.severity].rank);
  const notable = findings.filter((f) => f.severity !== 'INFORMATIONAL');
  const notes = findings.filter((f) => f.severity === 'INFORMATIONAL');

  return (
    <section aria-label={`Automated screening for ${label}`} className="border-t border-border px-4 py-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="flex items-center gap-2 text-button text-ink">
          <ShieldAlert aria-hidden="true" width={16} height={16} className="text-navy" />
          Automated screening
          {run && <StatusBadge tone={RESULT[run.overall_result].tone} label={RESULT[run.overall_result].label} />}
        </h3>
        <div className="flex flex-wrap items-center gap-2">
          {run && (
            <span className="text-meta text-ink-secondary">
              Run {run.run_no} · {formatDateTime(run.completed_at)}
            </span>
          )}
          {screening && screening.run_count > 0 && (
            <Button variant="ghost" onClick={() => setHistoryOpen(true)} aria-label={`Screening history for ${label}`}>
              <History aria-hidden="true" width={16} height={16} />
              History ({screening.run_count})
            </Button>
          )}
          {canRerun && (
            <Button
              variant="secondary"
              loading={rerun.isPending}
              onClick={() =>
                rerun.mutate(documentId, {
                  onSuccess: (r) => toast.success(`Screening run ${r.run_no} completed`, 'Earlier runs are kept in the history.'),
                })
              }
              aria-label={`Run screening again for ${label}`}
            >
              <RefreshCw aria-hidden="true" width={16} height={16} />
              Run again
            </Button>
          )}
        </div>
      </div>

      {rerun.isError && (
        <Alert tone="error" className="mt-2">
          {problemMessage(rerun.error)}
        </Alert>
      )}

      {!run ? (
        <p className="mt-2 text-body text-ink-secondary">Not screened yet. Screening runs after the document is read.</p>
      ) : (
        <div className="mt-2 flex flex-col gap-2">
          <p className="text-meta text-ink-secondary">{run.meaning}</p>
          {notable.length > 0 ? (
            <ul aria-label={`Screening findings for ${label}`} className="flex flex-col gap-2">
              {notable.map((f) => (
                <li key={f.id}>
                  <FindingCard f={f} />
                </li>
              ))}
            </ul>
          ) : (
            <p className="text-body text-ink">No findings that need attention.</p>
          )}
          {checkOf(run, 'template_comparison') && <TemplateComparisonDetails check={checkOf(run, 'template_comparison') as ScreeningCheck} label={label} />}
          {(run.artifacts?.length ?? 0) > 0 && <ScreeningVisuals artifacts={run.artifacts ?? []} label={label} />}
          {notes.length > 0 && (
            <details className="text-meta">
              <summary className="focus-ring cursor-pointer rounded-sm font-semibold text-blue">
                {notes.length} informational note{notes.length === 1 ? '' : 's'}
              </summary>
              <ul className="mt-2 flex flex-col gap-2">
                {notes.map((f) => (
                  <li key={f.id}>
                    <FindingCard f={f} />
                  </li>
                ))}
              </ul>
            </details>
          )}
          <details className="text-meta">
            <summary className="focus-ring cursor-pointer rounded-sm font-semibold text-blue">Checks performed ({run.checks.length})</summary>
            {run.checks.length === 0 ? (
              <EmptyState title="No checks recorded" />
            ) : (
              <ul className="mt-2 flex flex-col gap-1">
                {run.checks.map((c) => (
                  <li key={c.provider} className="text-ink">
                    <span className="font-semibold">{PROVIDER_LABEL[c.provider] ?? c.provider}</span>
                    {' · '}
                    {checkResultText(c.result_code, c.status)}
                    <span className="text-ink-secondary">
                      {' '}
                      ({c.tool}
                      {c.tool_version && c.tool_version !== '-' ? ` ${c.tool_version}` : ''}){c.warnings.length ? ` · ${c.warnings.join(' ')}` : ''}
                    </span>
                  </li>
                ))}
              </ul>
            )}
          </details>
        </div>
      )}
      {historyOpen && <HistoryDrawer caseId={caseId} documentId={documentId} label={label} onClose={() => setHistoryOpen(false)} />}
    </section>
  );
}
