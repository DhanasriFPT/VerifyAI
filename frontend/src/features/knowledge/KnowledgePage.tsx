import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Download, Plus } from 'lucide-react';
import { useState } from 'react';
import {
  Alert, Button, Card, Checkbox, DetailList, EmptyState, ErrorState, Input, LoadingState, Modal, PageHeader, StatusBadge, Textarea,
} from '../../design-system';
import { apiFetch } from '../../lib/api';
import { formatDateTime } from '../../lib/format';
import { problemMessage } from '../../lib/problems';
import { hasPermission, useMe } from '../auth/useAuth';
import { AssistantStatus } from './AssistantStatus';

type Audience = 'CANDIDATE' | 'HR' | 'ANALYST' | 'AUDITOR' | 'ADMIN';

export interface Guide {
  id: string;
  key: string;
  version_no: number;
  title: string;
  category: string;
  audiences: Audience[];
  body: string;
  content_sha256: string;
  origin: 'STARTER' | 'ORGANIZATION';
  status: 'DRAFT' | 'APPROVED' | 'RETIRED';
  created_at: string;
  approved_by_name: string | null;
  approved_at: string | null;
}

const AUDIENCES: Array<[Audience, string]> = [
  ['CANDIDATE', 'Candidate'],
  ['HR', 'HR'],
  ['ANALYST', 'BGV Analyst'],
  ['AUDITOR', 'Auditor'],
  ['ADMIN', 'Admin'],
];
const audienceText = (a: Audience[]) => AUDIENCES.filter(([k]) => a.includes(k)).map(([, label]) => label).join(', ');
const KEY = ['knowledge'];

function useAct<V>(path: (v: V) => string, body: (v: V) => unknown) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (v: V) => apiFetch<unknown>(path(v), { method: 'POST', body: body(v) }),
    onSuccess: () => void qc.invalidateQueries({ queryKey: KEY }),
  });
}

function Status({ status }: { status: Guide['status'] }) {
  if (status === 'APPROVED') return <StatusBadge tone="ok" label="Approved" />;
  return status === 'DRAFT' ? <StatusBadge tone="incomplete" label="Draft" /> : <StatusBadge tone="neutral" label="Retired" />;
}

/** Add a guide, or (with `from`) write a new version of one. */
function EditDialog({ from, onClose }: { from: Guide | null; onClose: () => void }) {
  const [title, setTitle] = useState(from?.title ?? '');
  const [category, setCategory] = useState(from?.category ?? '');
  const [audiences, setAudiences] = useState<Audience[]>(from?.audiences ?? []);
  const [body, setBody] = useState(from?.body ?? '');
  const save = useAct(
    () => '/knowledge',
    () => ({ key: from?.key ?? null, title, category, audiences, body }),
  );
  return (
    <Modal
      open
      size="lg"
      onOpenChange={(o) => !o && onClose()}
      title={from ? `New version of ${from.title}` : 'Add a guide'}
      description="It is saved as a draft. The assistant uses it only after it is approved."
      footer={
        <>
          <Button variant="secondary" onClick={onClose}>
            Cancel
          </Button>
          <Button
            loading={save.isPending}
            disabled={title.trim().length < 3 || category.trim().length < 2 || audiences.length === 0 || body.trim().length < 20}
            onClick={() => save.mutate(undefined, { onSuccess: onClose })}
          >
            Save draft
          </Button>
        </>
      }
    >
      <div className="flex flex-col gap-4">
        {save.isError && <Alert tone="error">{problemMessage(save.error)}</Alert>}
        <Input label="Title" value={title} maxLength={160} onChange={(e) => setTitle(e.target.value)} />
        <Input label="Category" value={category} maxLength={60} onChange={(e) => setCategory(e.target.value)} />
        <fieldset>
          <legend className="text-button text-ink">Who may read it</legend>
          {AUDIENCES.map(([key, label]) => (
            <Checkbox
              key={key}
              label={label}
              checked={audiences.includes(key)}
              onChange={(e) => setAudiences((old) => (e.target.checked ? [...old, key] : old.filter((x) => x !== key)))}
            />
          ))}
        </fieldset>
        <Textarea
          label="Text"
          hint="Start each topic with a line like: ## How to upload a document"
          rows={14}
          maxLength={20000}
          value={body}
          onChange={(e) => setBody(e.target.value)}
        />
      </div>
    </Modal>
  );
}

function ReadDialog({ guide, onClose, onEdit }: { guide: Guide; onClose: () => void; onEdit: () => void }) {
  const [read, setRead] = useState(false);
  const approve = useAct(
    () => `/knowledge/${guide.id}/approve`,
    () => ({ content_sha256: guide.content_sha256, confirm: true }),
  );
  const retire = useAct(
    () => `/knowledge/${guide.id}/retire`,
    () => undefined,
  );
  const done = { onSuccess: onClose };
  return (
    <Modal
      open
      size="lg"
      onOpenChange={(o) => !o && onClose()}
      title={`${guide.title} (version ${guide.version_no})`}
      footer={
        <>
          <Button variant="secondary" onClick={onEdit}>
            Edit as new version
          </Button>
          {guide.status !== 'RETIRED' && (
            <Button variant="secondary" loading={retire.isPending} onClick={() => retire.mutate(undefined, done)}>
              Retire
            </Button>
          )}
          {guide.status === 'DRAFT' && (
            <Button loading={approve.isPending} disabled={!read} onClick={() => approve.mutate(undefined, done)}>
              Approve
            </Button>
          )}
        </>
      }
    >
      <div className="flex flex-col gap-4">
        {(approve.isError || retire.isError) && <Alert tone="error">{problemMessage(approve.error ?? retire.error)}</Alert>}
        <DetailList
          items={[
            ['Who may read it', audienceText(guide.audiences)],
            ['Category', guide.category],
            ...(guide.approved_at ? ([['Approved', `${guide.approved_by_name ?? 'A staff member'}, ${formatDateTime(guide.approved_at)}`]] as Array<[string, string]>) : []),
          ]}
        />
        <p className="whitespace-pre-line rounded-md border border-border bg-canvas p-3 text-body text-ink">{guide.body}</p>
        {guide.status === 'DRAFT' && (
          <Checkbox label="I have read this text and it is correct for our organization." checked={read} onChange={(e) => setRead(e.target.checked)} />
        )}
      </div>
    </Modal>
  );
}

export function KnowledgePage() {
  const me = useMe().data;
  const guides = useQuery({ queryKey: KEY, queryFn: ({ signal }) => apiFetch<Guide[]>('/knowledge', { signal }) });
  const starter = useAct(
    () => '/knowledge/starter',
    () => undefined,
  );
  const [reading, setReading] = useState<Guide | null>(null);
  const [editing, setEditing] = useState<{ from: Guide | null } | null>(null);
  const [showRetired, setShowRetired] = useState(false);
  const rows = (guides.data ?? []).filter((g) => showRetired || g.status !== 'RETIRED');

  return (
    <>
      <PageHeader
        title="Assistant Guides"
        description="Texts the VerifyAI Assistant may quote. Drafts are never used."
        actions={
          <>
            <Button variant="secondary" loading={starter.isPending} onClick={() => starter.mutate(undefined)}>
              <Download aria-hidden="true" width={16} height={16} />
              Add starter guides
            </Button>
            <Button onClick={() => setEditing({ from: null })}>
              <Plus aria-hidden="true" width={16} height={16} />
              Add a guide
            </Button>
          </>
        }
      />
      <div className="flex flex-col gap-4">
        {starter.isError && <Alert tone="error">{problemMessage(starter.error)}</Alert>}
        <Checkbox label="Show retired" checked={showRetired} onChange={(e) => setShowRetired(e.target.checked)} />
        {guides.isPending && <LoadingState label="Loading guides" />}
        {guides.isError && <ErrorState description={problemMessage(guides.error)} onRetry={() => void guides.refetch()} />}
        {guides.isSuccess && rows.length === 0 && (
          <EmptyState title="No guides" description="Add the starter guides, read them, and approve the ones that fit." />
        )}
        {rows.length > 0 && (
          <Card title="Guides">
            <ul aria-label="Guides" className="flex flex-col divide-y divide-border">
              {rows.map((g) => (
                <li key={g.id} className="flex flex-wrap items-center gap-3 py-3">
                  <div className="min-w-0 flex-1">
                    <p className="text-body font-semibold text-ink">
                      {g.title} <span className="font-normal text-ink-secondary">(version {g.version_no})</span>
                    </p>
                    <p className="text-meta text-ink-secondary">
                      {g.category} · {audienceText(g.audiences)}
                    </p>
                  </div>
                  <Status status={g.status} />
                  <Button variant="secondary" aria-label={`Read ${g.title}, version ${g.version_no}`} onClick={() => setReading(g)}>
                    Read
                  </Button>
                </li>
              ))}
            </ul>
          </Card>
        )}
        {hasPermission(me, 'chat:manage') && <AssistantStatus />}
      </div>
      {reading && (
        <ReadDialog
          key={reading.id}
          guide={reading}
          onClose={() => setReading(null)}
          onEdit={() => {
            setEditing({ from: reading });
            setReading(null);
          }}
        />
      )}
      {editing && <EditDialog from={editing.from} onClose={() => setEditing(null)} />}
    </>
  );
}
