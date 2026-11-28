import { Plus, Trash2 } from 'lucide-react';
import { useEffect, useMemo, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import {
  Alert,
  Button,
  Card,
  Checkbox,
  DEFAULT_DOCUMENT_RULE,
  ErrorState,
  FileUploader,
  Input,
  PageHeader,
  Select,
  Skeleton,
  Textarea,
  useToast,
} from '../../design-system';
import { fieldErrors, problemMessage } from '../../lib/problems';
import { EVIDENCE_LABELS } from '../cases/presentation';
import {
  REGION_KIND_LABEL,
  REGION_KINDS,
  SOURCE_LABEL,
  SOURCES,
  useAnalyzeSample,
  useCreateTemplate,
  useTemplate,
  type Region,
  type RegionKind,
  type SampleAnalysis,
  type TemplateSource,
} from './api';
import { RegionCanvas } from './RegionCanvas';

const DOC_TYPES = Object.entries(EVIDENCE_LABELS).map(([value, label]) => ({
  value,
  label,
}));
const SHORT: Record<RegionKind, string> = {
  LOGO: 'Logo',
  LABEL: 'Label',
  FIELD: 'Field',
  STAMP: 'Stamp',
  SIGNATURE: 'Signature',
  QR_CODE: 'QR code',
  OTHER: 'Area',
};
const round = (v: number) => Math.round(v * 10000) / 10000;

function PercentInput({ label, value, onChange }: { label: string; value: number; onChange: (v: number) => void }) {
  return (
    <Input
      label={label}
      type="number"
      min={0}
      max={100}
      step={0.5}
      value={(value * 100).toFixed(1)}
      onChange={(e) => {
        const n = Number(e.currentTarget.value);
        if (!Number.isNaN(n)) onChange(round(Math.min(Math.max(n, 0), 100) / 100));
      }}
    />
  );
}

/** Create a reference template, or a new version of an existing one (``templateId`` route). */
export function TemplateEditorPage() {
  const { templateId } = useParams();
  const isVersion = Boolean(templateId);
  const base = useTemplate(templateId);
  const analyze = useAnalyzeSample();
  const create = useCreateTemplate();
  const navigate = useNavigate();
  const toast = useToast();

  const [files, setFiles] = useState<File[]>([]);
  const [analysis, setAnalysis] = useState<SampleAnalysis | null>(null);
  const [name, setName] = useState('');
  const [docType, setDocType] = useState('EXPERIENCE_LETTER');
  const [issuer, setIssuer] = useState('');
  const [source, setSource] = useState<TemplateSource>('ORGANIZATION_SUPPLIED');
  const [note, setNote] = useState('');
  const [attested, setAttested] = useState(false);
  const [regions, setRegions] = useState<Region[]>([]);
  const [labelsText, setLabelsText] = useState('');
  const [newKind, setNewKind] = useState<RegionKind>('LOGO');
  const [selected, setSelected] = useState<number | null>(null);
  const [touched, setTouched] = useState(false);
  const [prefilled, setPrefilled] = useState(false);

  useEffect(() => {
    if (!isVersion || prefilled || !base.data) return;
    const t = base.data;
    setName(t.name);
    setDocType(t.document_type);
    setIssuer(t.issuer_name ?? '');
    setSource(t.source);
    setNote(t.source_note ?? '');
    setRegions(t.regions);
    setLabelsText(t.expected_labels.join('\n'));
    setPrefilled(true);
  }, [isVersion, prefilled, base.data]);

  const file = files[0] ?? null;
  const chooseFile = (next: File[]) => {
    setFiles(next);
    setAnalysis(null);
    if (!next[0]) return;
    analyze.mutate(next[0], {
      onSuccess: (a) => {
        setAnalysis(a);
        if (!labelsText.trim() && a.suggested_labels.length) setLabelsText(a.suggested_labels.join('\n'));
        if (regions.length === 0 && a.suggested_regions.length) setRegions(a.suggested_regions);
      },
    });
  };

  const labels = useMemo(
    () =>
      Array.from(
        new Set(
          labelsText
            .split('\n')
            .map((l) => l.trim())
            .filter(Boolean),
        ),
      ),
    [labelsText],
  );
  const problems = {
    file: !file ? 'Choose a sample file.' : analyze.isError ? problemMessage(analyze.error) : undefined,
    name: name.trim().length < 2 ? 'Enter a name of at least 2 characters.' : undefined,
    attested: !attested ? 'Confirm where the sample comes from.' : undefined,
    labels: labels.some((l) => l.length > 60) ? 'Each label can be at most 60 characters.' : undefined,
  };
  const server = fieldErrors(create.error);
  const valid = !Object.values(problems).some(Boolean) && Boolean(analysis);

  const update = (i: number, patch: Partial<Region>) => setRegions((rs) => rs.map((r, j) => (j === i ? { ...r, ...patch } : r)));
  const addRegion = (box: Pick<Region, 'x' | 'y' | 'w' | 'h'>) => {
    const n = regions.filter((r) => r.kind === newKind).length + 1;
    setRegions((rs) => [...rs, { label: `${SHORT[newKind]} ${n}`, kind: newKind, ...box }]);
    setSelected(regions.length);
  };

  const submit = () => {
    setTouched(true);
    if (!valid || !file) return;
    create.mutate(
      {
        file,
        input: {
          name: name.trim(),
          document_type: docType,
          issuer_name: issuer.trim() || null,
          source,
          source_note: note.trim() || null,
          not_from_government_source: attested,
          regions: regions.map((r) => ({
            ...r,
            x: round(r.x),
            y: round(r.y),
            w: round(r.w),
            h: round(r.h),
          })),
          expected_labels: labels,
          ...(isVersion && base.data ? { template_key: base.data.template_key } : {}),
        },
      },
      {
        onSuccess: (t) => {
          toast.success(isVersion ? `Version ${t.version_no} saved` : 'Template added', 'Screening uses it for new document checks.');
          navigate(`/templates/${t.id}`);
        },
      },
    );
  };

  if (isVersion && base.isPending) return <Skeleton lines={6} label="Loading template" />;
  if (isVersion && base.isError) return <ErrorState description={problemMessage(base.error)} onRetry={() => void base.refetch()} />;

  const image = analysis?.image_data_url ?? (isVersion ? base.data?.image_url : undefined);
  const show = (msg: string | undefined) => (touched ? msg : undefined);

  return (
    <>
      <PageHeader
        title={isVersion ? `New version of ${base.data?.name ?? 'template'}` : 'Add reference template'}
        description="Upload your organisation’s own sample, mark the areas to compare and list the printed labels."
      />
      <Alert tone="info" className="mb-4">
        Use only your organisation’s own material: synthetic demo samples, samples supplied voluntarily (by your organisation, or by the candidate’s
        organisation with permission) or internally approved samples. Never download templates from government websites or systems. A sample is stored encrypted
        and is visible only inside your organisation.
      </Alert>

      <div className="grid gap-4 xl:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
        <div className="flex flex-col gap-4">
          <Card title="1. Reference sample" description="PDF, PNG or JPG. The first page is used.">
            <FileUploader label="Sample file" rule={DEFAULT_DOCUMENT_RULE} files={files} onFilesChange={chooseFile} disabled={create.isPending} />
            {analyze.isPending && (
              <p className="mt-2 text-meta text-ink-secondary" role="status">
                Reading the sample…
              </p>
            )}
            {show(problems.file) && <p className="mt-2 text-meta text-status-error">{problems.file}</p>}
            {analysis && (
              <p className="mt-2 text-meta text-ink-secondary">
                {analysis.has_text_layer
                  ? `Digital document: ${analysis.suggested_labels.length} printed label(s) suggested; fonts ${analysis.fonts.join(', ') || 'not found'}.`
                  : 'Scan or photo: printed labels and fonts cannot be compared automatically; layout areas can.'}
                {analysis.suggested_regions.length > 0 && ` ${analysis.suggested_regions.length} code position(s) found.`}
              </p>
            )}
            {isVersion && !analysis && (
              <p className="mt-2 text-meta text-ink-secondary">
                A new version needs a new sample. The areas of the current version are shown until you choose one.
              </p>
            )}
          </Card>

          <Card
            title="2. Areas to compare"
            description="Choose an area type, then drag on the page to mark it. Logos, stamps and other fixed areas are compared visually; signatures and field values only for presence."
          >
            <div className="mb-3 max-w-xs">
              <Select
                label="Type of the next area"
                value={newKind}
                onChange={(e) => setNewKind(e.currentTarget.value as RegionKind)}
                options={REGION_KINDS.map((k) => ({
                  value: k,
                  label: REGION_KIND_LABEL[k],
                }))}
              />
            </div>
            {image ? (
              <RegionCanvas
                src={image}
                alt="Reference sample page. Drag to mark an area."
                regions={regions}
                selected={selected}
                onSelect={setSelected}
                onDraw={addRegion}
              />
            ) : (
              <p className="rounded-md border border-dashed border-border px-4 py-10 text-center text-body text-ink-secondary">
                Choose a sample file to mark areas.
              </p>
            )}
            <div className="mt-3 flex flex-wrap items-center justify-between gap-2">
              <p className="text-meta text-ink-secondary">{regions.length} area(s) marked.</p>
              <Button variant="secondary" disabled={!image} onClick={() => addRegion({ x: 0.4, y: 0.4, w: 0.2, h: 0.08 })}>
                <Plus aria-hidden="true" width={16} height={16} />
                Add area without drawing
              </Button>
            </div>
            {regions.length > 0 && (
              <ul className="mt-3 flex flex-col gap-3" aria-label="Marked areas">
                {regions.map((r, i) => (
                  <li key={i} className={`rounded-md border px-3 py-3 ${selected === i ? 'border-blue' : 'border-border'}`}>
                    <div className="grid gap-2 sm:grid-cols-2">
                      <Input
                        label={`Area ${i + 1} name`}
                        value={r.label}
                        maxLength={60}
                        onChange={(e) => update(i, { label: e.currentTarget.value })}
                        onFocus={() => setSelected(i)}
                      />
                      <Select
                        label={`Area ${i + 1} type`}
                        value={r.kind}
                        onChange={(e) =>
                          update(i, {
                            kind: e.currentTarget.value as RegionKind,
                          })
                        }
                        options={REGION_KINDS.map((k) => ({
                          value: k,
                          label: REGION_KIND_LABEL[k],
                        }))}
                      />
                    </div>
                    <details className="mt-2 text-meta">
                      <summary className="focus-ring cursor-pointer rounded-sm font-semibold text-blue">Position (% of the page)</summary>
                      <div className="mt-2 grid grid-cols-2 gap-2 sm:grid-cols-4">
                        <PercentInput label="Left" value={r.x} onChange={(v) => update(i, { x: Math.min(v, 1 - r.w) })} />
                        <PercentInput label="Top" value={r.y} onChange={(v) => update(i, { y: Math.min(v, 1 - r.h) })} />
                        <PercentInput
                          label="Width"
                          value={r.w}
                          onChange={(v) =>
                            update(i, {
                              w: Math.max(Math.min(v, 1 - r.x), 0.01),
                            })
                          }
                        />
                        <PercentInput
                          label="Height"
                          value={r.h}
                          onChange={(v) =>
                            update(i, {
                              h: Math.max(Math.min(v, 1 - r.y), 0.01),
                            })
                          }
                        />
                      </div>
                    </details>
                    <div className="mt-2 flex justify-end">
                      <Button variant="ghost" onClick={() => setRegions((rs) => rs.filter((_, j) => j !== i))} aria-label={`Remove ${r.label}`}>
                        <Trash2 aria-hidden="true" width={16} height={16} />
                        Remove
                      </Button>
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </Card>
        </div>

        <div className="flex flex-col gap-4">
          <Card title="3. Details">
            <div className="flex flex-col gap-3">
              <Input
                label="Template name"
                value={name}
                maxLength={120}
                required
                onChange={(e) => setName(e.currentTarget.value)}
                error={show(problems.name) ?? server.name}
              />
              <Select
                label="Document type"
                value={docType}
                disabled={isVersion}
                hint={isVersion ? 'A new version keeps the document type.' : undefined}
                onChange={(e) => setDocType(e.currentTarget.value)}
                options={DOC_TYPES}
              />
              <Input
                label="Issuer named on the document (optional)"
                hint="When set, the template is used only for documents that name this issuer."
                value={issuer}
                maxLength={160}
                onChange={(e) => setIssuer(e.currentTarget.value)}
              />
              <Select
                label="Where the sample comes from"
                value={source}
                onChange={(e) => setSource(e.currentTarget.value as TemplateSource)}
                options={SOURCES.map((s) => ({
                  value: s,
                  label: SOURCE_LABEL[s],
                }))}
              />
              <Textarea
                label="Source note (optional)"
                hint="For example who supplied it and when."
                value={note}
                maxLength={1000}
                rows={2}
                onChange={(e) => setNote(e.currentTarget.value)}
              />
              <Checkbox
                label="This sample was not obtained from a government website or system"
                description="Required. Only your organisation’s own or voluntarily supplied material may be used."
                checked={attested}
                onChange={(e) => setAttested(e.currentTarget.checked)}
                error={show(problems.attested)}
              />
            </div>
          </Card>
          <Card title="4. Printed labels" description="One per line, exactly as printed. Checked on digital documents only.">
            <Textarea
              label="Expected labels"
              value={labelsText}
              rows={7}
              onChange={(e) => setLabelsText(e.currentTarget.value)}
              error={show(problems.labels)}
            />
            <p className="mt-1 text-meta text-ink-secondary">{labels.length} label(s).</p>
          </Card>
          {create.isError && <Alert tone="error">{problemMessage(create.error)}</Alert>}
          <div className="flex flex-wrap justify-end gap-2">
            <Link
              to={isVersion ? `/templates/${templateId}` : '/templates'}
              className="focus-ring inline-flex items-center rounded-md border border-border bg-card px-4 py-2 text-button text-ink hover:bg-canvas"
            >
              Cancel
            </Link>
            <Button onClick={submit} loading={create.isPending} disabled={analyze.isPending}>
              {isVersion ? 'Save new version' : 'Save template'}
            </Button>
          </div>
        </div>
      </div>
    </>
  );
}
