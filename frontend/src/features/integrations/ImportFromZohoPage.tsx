import { ArrowLeft, ArrowRight, Download, RefreshCw, Search } from 'lucide-react';
import { useEffect, useMemo, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  Alert,
  Button,
  Card,
  Checkbox,
  ConfirmDialog,
  DataTable,
  EmptyState,
  ErrorState,
  Input,
  LoadingState,
  MetricCard,
  PageHeader,
  Select,
  StatusBadge,
  type Column,
  type StatusTone,
} from '../../design-system';
import { ApiError } from '../../lib/api';
import { formatDate } from '../../lib/format';
import { linkClass } from '../../lib/linkStyles';
import { problemMessage } from '../../lib/problems';
import { hasPermission, useMe } from '../auth/useAuth';
import { useEmployeePreview, useImportEmployees, type ImportAction, type ImportItem, type ImportResponse, type ImportResult, type PreviewRequest, type PreviewRow } from './api';

const PAGE_SIZE = 50;

const TARGET_LABEL: Record<string, string> = {
  external_employee_id: 'Zoho employee ID',
  first_name: 'First name',
  last_name: 'Last name',
  full_name: 'Full name',
  email: 'Email',
  phone: 'Phone',
  department: 'Department',
  designation: 'Designation',
  joining_date: 'Joining date',
  location: 'Location',
  employment_status: 'Employment status',
};

const FIELD_LABEL: Record<string, string> = {
  full_name: 'name',
  phone: 'phone',
  position: 'position',
  department: 'department',
  location: 'location',
  expected_joining_date: 'joining date',
};

const ACTION: Record<ImportAction, { tone: StatusTone; label: string }> = {
  CREATE: { tone: 'ok', label: 'New candidate' },
  UPDATE: { tone: 'neutral', label: 'Already imported' },
  LINK: { tone: 'review', label: 'Same email in VerifyAI' },
  BLOCKED: { tone: 'incomplete', label: 'Cannot be imported' },
};

const RESULT: Record<ImportResult, { tone: StatusTone; label: string }> = {
  CREATED: { tone: 'ok', label: 'Candidate created' },
  LINKED: { tone: 'ok', label: 'Linked to existing candidate' },
  UPDATED: { tone: 'ok', label: 'Candidate updated' },
  UNCHANGED: { tone: 'neutral', label: 'No changes' },
  SKIPPED: { tone: 'incomplete', label: 'Not imported' },
  NOT_FOUND: { tone: 'incomplete', label: 'Not found in Zoho' },
};

const importable = (r: PreviewRow) => r.action !== 'BLOCKED' && !!r.external_employee_id;

function Notes({ items }: { items: string[] }) {
  if (items.length === 0) return null;
  return (
    <ul className="list-disc pl-4 text-meta text-ink-secondary">
      {items.map((i) => (
        <li key={i}>{i}</li>
      ))}
    </ul>
  );
}

function PreviewResult({ r }: { r: PreviewRow }) {
  const a = ACTION[r.action];
  const c = r.existing_candidate;
  return (
    <span className="flex flex-col items-start gap-1">
      <StatusBadge tone={a.tone} label={a.label} />
      {c && (
        <Link to={`/candidates/${c.id}`} className={`${linkClass} text-meta`}>
          {c.match === 'ZOHO_ID' ? `Imported as ${c.candidate_code}` : `Same email as ${c.candidate_code}`}
        </Link>
      )}
      <Notes items={[...r.issues, ...r.warnings]} />
    </span>
  );
}

function ImportResults({ result, onClose, canStartCase }: { result: ImportResponse; onClose: () => void; canStartCase: boolean }) {
  const s = result.summary;
  const done = (s.created ?? 0) + (s.linked ?? 0) + (s.updated ?? 0) + (s.unchanged ?? 0);
  const problems = (s.skipped ?? 0) + (s.not_found ?? 0);
  const columns: Column<ImportItem>[] = [
    { key: 'id', header: 'Zoho ID', nowrap: true, render: (i) => i.external_employee_id },
    { key: 'name', header: 'Employee', render: (i) => i.full_name ?? '-' },
    {
      key: 'result',
      header: 'Result',
      className: 'min-w-[16rem] px-3 py-3 align-middle',
      render: (i) => (
        <span className="flex flex-col items-start gap-1">
          <StatusBadge tone={RESULT[i.result].tone} label={RESULT[i.result].label} />
          {i.changed_fields.length > 0 && i.result !== 'CREATED' && (
            <span className="text-meta text-ink-secondary">Updated: {i.changed_fields.map((f) => FIELD_LABEL[f] ?? f).join(', ')}</span>
          )}
          <Notes items={i.messages} />
        </span>
      ),
    },
    {
      key: 'candidate',
      header: 'Candidate',
      nowrap: true,
      render: (i) =>
        i.candidate && i.result !== 'SKIPPED' && i.result !== 'NOT_FOUND' ? (
          <span className="flex flex-col items-start gap-1">
            <Link to={`/candidates/${i.candidate.id}`} className={linkClass}>
              {i.candidate.candidate_code}
            </Link>
            {canStartCase && (
              <Link to={`/cases/new?candidateId=${i.candidate.id}`} className={`${linkClass} text-meta`} aria-label={`Start preliminary BGV for ${i.full_name ?? i.candidate.candidate_code}`}>
                Start preliminary BGV
              </Link>
            )}
          </span>
        ) : (
          '-'
        ),
    },
  ];
  return (
    <Card title="Import result" className="mb-4">
      <div className="flex flex-col gap-3">
        <Alert tone={problems ? 'warning' : 'info'}>
          {s.created ?? 0} created, {s.linked ?? 0} linked, {s.updated ?? 0} updated, {s.unchanged ?? 0} unchanged
          {problems ? `, ${problems} not imported` : ''}. {done > 0 && 'No duplicate candidates were created.'}
        </Alert>
        <DataTable caption="Zoho import result" rows={result.items} rowKey={(i) => i.external_employee_id} columns={columns} pageSize={0} />
        <div>
          <Button variant="ghost" onClick={onClose}>
            Close result
          </Button>
        </div>
      </div>
    </Card>
  );
}

/** HR: Candidates -> Import from Zoho. Preview a page of Zoho People employees and import the selected ones. */
export function ImportFromZohoPage() {
  const me = useMe().data;
  const preview = useEmployeePreview();
  const runImport = useImportEmployees();
  const [request, setRequest] = useState<PreviewRequest>({ start: 1, limit: PAGE_SIZE });
  const [history, setHistory] = useState<number[]>([]);
  const [searchBy, setSearchBy] = useState<'email' | 'employee_id'>('email');
  const [term, setTerm] = useState('');
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [confirming, setConfirming] = useState(false);
  const [linkConfirmed, setLinkConfirmed] = useState(false);
  const [result, setResult] = useState<ImportResponse | null>(null);
  const loaded = useRef(false);

  const load = (r: PreviewRequest) => {
    setRequest(r);
    setSelected(new Set());
    preview.mutate(r);
  };
  useEffect(() => {
    if (loaded.current) return;
    loaded.current = true;
    preview.mutate(request);
    // Load the first page once when the page opens.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const data = preview.data;
  const notConnected = preview.error instanceof ApiError && preview.error.status === 409;
  const searching = Boolean(request.search);
  const rows = useMemo(() => data?.items ?? [], [data]);
  const selectable = rows.filter(importable);
  const chosen = rows.filter((r) => r.external_employee_id && selected.has(r.external_employee_id));
  const count = (a: ImportAction) => chosen.filter((r) => r.action === a).length;
  const allSelected = selectable.length > 0 && selectable.every((r) => selected.has(r.external_employee_id ?? ''));

  const toggle = (id: string, on: boolean) =>
    setSelected((s) => {
      const next = new Set(s);
      if (on) next.add(id);
      else next.delete(id);
      return next;
    });

  const submit = () => {
    runImport.mutate(
      { ...request, employee_ids: chosen.map((r) => r.external_employee_id ?? ''), confirm_email_links: linkConfirmed },
      {
        onSuccess: (res) => {
          setResult(res);
          setConfirming(false);
          load(request); // show the new state of each employee
        },
      },
    );
  };

  const columns: Column<PreviewRow>[] = [
    {
      key: 'select',
      header: 'Select',
      render: (r) =>
        importable(r) ? (
          <input
            type="checkbox"
            className="focus-ring h-4 w-4 cursor-pointer rounded border-border-input accent-blue"
            aria-label={`Select ${r.full_name ?? r.external_employee_id}`}
            checked={selected.has(r.external_employee_id ?? '')}
            onChange={(e) => toggle(r.external_employee_id ?? '', e.target.checked)}
          />
        ) : null,
    },
    { key: 'id', header: 'Zoho ID', nowrap: true, render: (r) => r.external_employee_id ?? <span className="text-ink-secondary">Missing</span> },
    {
      key: 'name',
      header: 'Employee',
      className: 'min-w-[12rem] px-3 py-3 align-middle',
      render: (r) => (
        <span>
          <span className="font-semibold">{r.full_name ?? 'Name missing'}</span>
          <span className="block break-all text-meta text-ink-secondary">{r.email ?? 'Email missing'}</span>
          {r.phone && <span className="block text-meta text-ink-secondary">{r.phone}</span>}
        </span>
      ),
    },
    {
      key: 'role',
      header: 'Department / designation',
      render: (r) => (
        <span>
          {r.department ?? '-'}
          <span className="block text-meta text-ink-secondary">{r.designation ?? '-'}</span>
        </span>
      ),
    },
    { key: 'joining', header: 'Joining date', nowrap: true, render: (r) => (r.joining_date ? formatDate(r.joining_date) : '-') },
    { key: 'status', header: 'Zoho status', nowrap: true, render: (r) => r.employment_status ?? '-' },
    { key: 'result', header: 'On import', className: 'min-w-[14rem] px-3 py-3 align-middle', render: (r) => <PreviewResult r={r} /> },
  ];

  return (
    <>
      <PageHeader
        title="Import from Zoho"
        description="Employees from your organisation’s Zoho People account, mapped to VerifyAI candidate fields."
        actions={
          <Link to="/candidates" className={`${linkClass} inline-flex items-center gap-1`}>
            <ArrowLeft aria-hidden="true" width={16} height={16} />
            Back to candidates
          </Link>
        }
      />
      <Alert tone="info" className="mb-4">
        Nothing changes until you select employees and import them. Each Zoho employee becomes at most one candidate: employees imported before are
        updated, never duplicated, and a candidate who already has the same email is linked only when you confirm it.
      </Alert>

      {result && <ImportResults result={result} onClose={() => setResult(null)} canStartCase={hasPermission(me, 'cases:manage')} />}

      <Card className="mb-4">
        <form
          role="search"
          aria-label="Find employees in Zoho People"
          className="flex flex-wrap items-end gap-3"
          onSubmit={(e) => {
            e.preventDefault();
            const value = term.trim();
            setHistory([]);
            load(value ? { search_by: searchBy, search: value, limit: PAGE_SIZE } : { start: 1, limit: PAGE_SIZE });
          }}
        >
          <Select
            id="zoho-search-by"
            label="Find by"
            className="w-48"
            options={[
              { value: 'email', label: 'Email (exact)' },
              { value: 'employee_id', label: 'Zoho employee ID' },
            ]}
            value={searchBy}
            onChange={(e) => setSearchBy(e.target.value as 'email' | 'employee_id')}
          />
          <Input id="zoho-search" label="Search Zoho People" className="w-72" maxLength={200} value={term} onChange={(e) => setTerm(e.target.value)} />
          <Button type="submit" variant="secondary" loading={preview.isPending && searching}>
            <Search aria-hidden="true" width={16} height={16} />
            Search
          </Button>
          {searching && (
            <Button
              type="button"
              variant="ghost"
              onClick={() => {
                setTerm('');
                setHistory([]);
                load({ start: 1, limit: PAGE_SIZE });
              }}
            >
              Show all employees
            </Button>
          )}
          <Button type="button" variant="ghost" onClick={() => load(request)} disabled={preview.isPending} aria-label="Reload from Zoho">
            <RefreshCw aria-hidden="true" width={16} height={16} />
          </Button>
        </form>
      </Card>

      {data && (
        <section aria-label="Preview summary" className="mb-4 grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
          <MetricCard label="Employees on this page" value={data.summary.fetched} description="Read from Zoho People just now." />
          <MetricCard label="Can be imported" value={data.summary.ready} description="All required fields present." accent="ok" />
          <MetricCard label="Cannot be imported" value={data.summary.with_issues} description="A required field is missing or invalid." accent="incomplete" />
          <MetricCard label="Already in VerifyAI" value={data.summary.already_in_verifyai} description={`${data.summary.already_linked} imported before.`} accent="review" />
        </section>
      )}

      <Card>
        {preview.isPending && <LoadingState compact label="Reading employees from Zoho People" />}
        {preview.isError && (
          <ErrorState title={notConnected ? 'Zoho People is not connected' : 'Zoho People could not be read'} description={problemMessage(preview.error)}>
            {notConnected && hasPermission(me, 'integrations:manage') && (
              <Link to="/integrations/zoho" className={linkClass}>
                Open Zoho People settings
              </Link>
            )}
          </ErrorState>
        )}
        {data && !preview.isPending && (
          <div className="flex flex-col gap-3">
            {data.missing_source_fields.length > 0 && (
              <Alert tone="warning">
                Zoho did not return these mapped fields: {data.missing_source_fields.map((f) => TARGET_LABEL[f] ?? f).join(', ')}. Ask an administrator to check
                the field mapping.
              </Alert>
            )}
            {data.mapping_version === null && (
              <Alert tone="warning">The field mapping has not been confirmed by an administrator yet. Suggested Zoho field names are used.</Alert>
            )}
            {data.note && <Alert tone="info">{data.note}</Alert>}
            {rows.length === 0 ? (
              <EmptyState title="No employees found" description={searching ? 'Check the search value and try again.' : 'Zoho People returned no employees.'} />
            ) : (
              <>
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <Checkbox
                    label="Select all employees that can be imported on this page"
                    checked={allSelected}
                    disabled={selectable.length === 0}
                    onChange={(e) => setSelected(e.target.checked ? new Set(selectable.map((r) => r.external_employee_id ?? '')) : new Set())}
                  />
                  <Button
                    disabled={chosen.length === 0}
                    onClick={() => {
                      setLinkConfirmed(false);
                      runImport.reset();
                      setConfirming(true);
                    }}
                  >
                    <Download aria-hidden="true" width={16} height={16} />
                    Import selected ({chosen.length})
                  </Button>
                </div>
                <DataTable caption="Zoho People employees (preview)" rows={rows} rowKey={(r) => r.zoho_record_id ?? `${r.external_employee_id}-${r.email}`} columns={columns} pageSize={0} />
              </>
            )}
            {!searching && (history.length > 0 || data.next_start) && (
              <nav aria-label="Zoho pages" className="flex items-center justify-between gap-2">
                <Button
                  variant="secondary"
                  disabled={history.length === 0}
                  onClick={() => {
                    const prev = history[history.length - 1] ?? 1;
                    setHistory((h) => h.slice(0, -1));
                    load({ start: prev, limit: PAGE_SIZE });
                  }}
                >
                  <ArrowLeft aria-hidden="true" width={16} height={16} />
                  Previous page
                </Button>
                <span className="text-meta text-ink-secondary">
                  Employees {data.start}–{data.start + rows.length - 1}
                </span>
                <Button
                  variant="secondary"
                  disabled={!data.next_start}
                  onClick={() => {
                    setHistory((h) => [...h, data.start]);
                    load({ start: data.next_start ?? 1, limit: PAGE_SIZE });
                  }}
                >
                  Next page
                  <ArrowRight aria-hidden="true" width={16} height={16} />
                </Button>
              </nav>
            )}
          </div>
        )}
      </Card>

      <ConfirmDialog
        open={confirming}
        onOpenChange={setConfirming}
        title={`Import ${chosen.length} employee${chosen.length === 1 ? '' : 's'}?`}
        confirmLabel="Import"
        busy={runImport.isPending}
        onConfirm={submit}
      >
        <div className="flex flex-col gap-3">
          <p>VerifyAI reads these employees from Zoho again and then:</p>
          <ul className="list-disc pl-5">
            {count('CREATE') > 0 && <li>creates {count('CREATE')} new candidate{count('CREATE') === 1 ? '' : 's'}</li>}
            {count('UPDATE') > 0 && <li>updates {count('UPDATE')} candidate{count('UPDATE') === 1 ? '' : 's'} imported before (name, phone, position, department, location, joining date)</li>}
            {count('LINK') > 0 && <li>{count('LINK')} employee{count('LINK') === 1 ? ' has' : 's have'} the same email as an existing candidate</li>}
          </ul>
          {count('LINK') > 0 && (
            <Checkbox
              label="Link them to the existing candidates"
              description="The existing candidate is kept and updated from Zoho; no second candidate is created. If you do not tick this, these employees are not imported."
              checked={linkConfirmed}
              onChange={(e) => setLinkConfirmed(e.target.checked)}
            />
          )}
          <p className="text-meta text-ink-secondary">An import never changes a candidate’s email or deletes anything. Every change is recorded in the audit trail.</p>
          {runImport.isError && <Alert tone="error">{problemMessage(runImport.error)}</Alert>}
        </div>
      </ConfirmDialog>
    </>
  );
}
