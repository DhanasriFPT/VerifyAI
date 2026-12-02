import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { apiFetch } from '../../lib/api';

/** Mirrors backend modules/integrations (Zoho People connection; tokens never reach the browser). */
export type ZohoStatus = 'NOT_CONFIGURED' | 'NOT_CONNECTED' | 'CONNECTED' | 'ERROR';

export interface ZohoConnection {
  provider: 'ZOHO_PEOPLE';
  configured: boolean;
  missing_settings: string[];
  environment_token_available: boolean;
  status: ZohoStatus;
  credential_source: 'OAUTH' | 'ENVIRONMENT' | null;
  accounts_server: string;
  api_base_url: string;
  redirect_uri: string | null;
  scopes: string | null;
  requested_scopes: string;
  connected_by_name: string | null;
  connected_at: string | null;
  last_tested_at: string | null;
  last_test_ok: boolean | null;
  last_error: string | null;
  last_sync_at: string | null;
}

export type SyncKind = 'CONNECTION_TEST' | 'EMPLOYEE_IMPORT' | 'STATUS_PUSH' | 'WEBHOOK';
export type SyncStatus = 'RUNNING' | 'SUCCEEDED' | 'PARTIAL' | 'FAILED';

export interface SyncLog {
  id: string;
  kind: SyncKind;
  status: SyncStatus;
  started_at: string;
  finished_at: string | null;
  triggered_by_name: string | null;
  summary: Record<string, number>;
  error: string | null;
}

export interface TestResult {
  ok: boolean;
  message: string;
  checked_at: string;
  connection: ZohoConnection;
}

export interface CallbackParams {
  state: string;
  code: string | null;
  accounts_server: string | null;
  error: string | null;
}

const BASE = '/integrations/zoho';
const KEY = ['integrations', 'zoho'] as const;

/** Full-page redirect to Zoho's consent screen (a seam so tests can observe it). */
export const browser = {
  assign: (url: string) => window.location.assign(url),
};

export function useZohoConnection() {
  return useQuery({ queryKey: KEY, queryFn: ({ signal }) => apiFetch<ZohoConnection>(BASE, { signal }) });
}

export function useZohoHistory() {
  return useQuery({ queryKey: [...KEY, 'history'], queryFn: ({ signal }) => apiFetch<SyncLog[]>(`${BASE}/history`, { signal }) });
}

function useRefresh() {
  const qc = useQueryClient();
  return (connection?: ZohoConnection) => {
    if (connection) qc.setQueryData(KEY, connection);
    void qc.invalidateQueries({ queryKey: KEY });
  };
}

export function useZohoConnect() {
  const refresh = useRefresh();
  return useMutation({
    mutationFn: (method: 'oauth' | 'environment_token') =>
      apiFetch<{ authorization_url: string | null; connection: ZohoConnection }>(`${BASE}/connect`, { method: 'POST', body: { method } }),
    onSuccess: (r) => {
      if (r.authorization_url) browser.assign(r.authorization_url);
      else refresh(r.connection);
    },
  });
}

export function useZohoCallback() {
  const refresh = useRefresh();
  return useMutation({
    mutationFn: (p: CallbackParams) => apiFetch<ZohoConnection>(`${BASE}/callback`, { method: 'POST', body: p }),
    onSuccess: (c) => refresh(c),
  });
}

export function useZohoTest() {
  const refresh = useRefresh();
  return useMutation({
    mutationFn: () => apiFetch<TestResult>(`${BASE}/test`, { method: 'POST' }),
    onSuccess: (r) => refresh(r.connection),
  });
}

export function useZohoDisconnect() {
  const refresh = useRefresh();
  return useMutation({
    mutationFn: () => apiFetch<ZohoConnection>(`${BASE}/disconnect`, { method: 'POST' }),
    onSuccess: (c) => refresh(c),
  });
}

// --- Milestone 2: field mapping and employee preview ---------------------------------------

export interface MappingTarget {
  key: string;
  label: string;
  required: boolean;
  help: string;
}

export interface FieldMapping {
  version_no: number | null;
  form_name: string;
  fields: Record<string, string>;
  date_format: string;
  date_formats: string[];
  targets: MappingTarget[];
  updated_by_name: string | null;
  updated_at: string | null;
}

export interface PreviewRow {
  zoho_record_id: string | null;
  external_employee_id: string | null;
  full_name: string | null;
  email: string | null;
  phone: string | null;
  department: string | null;
  designation: string | null;
  joining_date: string | null;
  location: string | null;
  employment_status: string | null;
  ready: boolean;
  /** What importing this employee would do. */
  action: ImportAction;
  issues: string[];
  warnings: string[];
  existing_candidate: ExistingCandidate | null;
}

export type ImportAction = 'CREATE' | 'UPDATE' | 'LINK' | 'BLOCKED';

/** match: ZOHO_ID = imported before (linked); EMAIL = same email, not linked yet. */
export interface ExistingCandidate {
  id: string;
  candidate_code: string;
  match: 'ZOHO_ID' | 'EMAIL';
}

export interface PreviewRequest {
  start?: number;
  limit?: number;
  search_by?: 'employee_id' | 'email';
  search?: string;
}

export interface EmployeePreview {
  items: PreviewRow[];
  start: number;
  limit: number;
  next_start: number | null;
  mapping_version: number | null;
  missing_source_fields: string[];
  summary: { fetched: number; ready: number; with_issues: number; already_in_verifyai: number; already_linked: number };
  note: string | null;
}

export function useZohoMapping() {
  return useQuery({ queryKey: [...KEY, 'mapping'], queryFn: ({ signal }) => apiFetch<FieldMapping>(`${BASE}/field-mapping`, { signal }) });
}

export function useSaveZohoMapping() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: { fields: Record<string, string>; date_format: string }) =>
      apiFetch<FieldMapping>(`${BASE}/field-mapping`, { method: 'PUT', body }),
    onSuccess: (m) => qc.setQueryData([...KEY, 'mapping'], m),
  });
}

/** Zoho field names from a small sample of records (names only, never values). */
export function useZohoFieldNames() {
  return useMutation({ mutationFn: () => apiFetch<string[]>(`${BASE}/fields`, { method: 'POST' }) });
}

/** One page of Zoho employees mapped for import. Read-only: nothing is created or stored. */
export function useEmployeePreview() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: PreviewRequest) => apiFetch<EmployeePreview>(`${BASE}/employees/preview`, { method: 'POST', body }),
    onSettled: () => void qc.invalidateQueries({ queryKey: [...KEY, 'history'] }),
  });
}

export type ImportResult = 'CREATED' | 'LINKED' | 'UPDATED' | 'UNCHANGED' | 'SKIPPED' | 'NOT_FOUND';

export interface ImportRequest extends PreviewRequest {
  employee_ids: string[];
  confirm_email_links: boolean;
}

export interface ImportItem {
  external_employee_id: string;
  full_name: string | null;
  result: ImportResult;
  candidate: ExistingCandidate | null;
  changed_fields: string[];
  messages: string[];
}

export interface ImportResponse {
  items: ImportItem[];
  summary: Record<string, number>;
  mapping_version: number | null;
}

/** Create, link or update candidates for the selected employees (the server re-reads Zoho). */
export function useImportEmployees() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: ImportRequest) => apiFetch<ImportResponse>(`${BASE}/employees/import`, { method: 'POST', body }),
    onSettled: () => {
      void qc.invalidateQueries({ queryKey: KEY });
      void qc.invalidateQueries({ queryKey: ['candidates'] });
    },
  });
}

// --- Milestone 10: BGV status sync to Zoho People -------------------------------------------

/** Which Zoho fields receive the case ID, BGV status, review status and completed date. */
export interface StatusMapping {
  /** null = never saved: status sync is off until an administrator maps the fields. */
  version_no: number | null;
  form_name: string;
  fields: Record<string, string>;
  date_format: string;
  date_formats: string[];
  targets: MappingTarget[];
  /** The fixed text sent for the optional "Result type" field. */
  result_type: string;
  updated_by_name: string | null;
  updated_at: string | null;
}

export type CaseSyncState =
  | 'READY'
  | 'UP_TO_DATE'
  | 'NOT_LINKED'
  | 'CANCELLED'
  | 'SUPERSEDED'
  | 'NOT_CONNECTED'
  | 'SCOPE_MISSING'
  | 'MAPPING_REQUIRED';

export interface StatusValueRow {
  key: string;
  label: string;
  zoho_field: string | null;
  value: string;
}

export interface StatusPush {
  result: 'SENT' | 'FAILED';
  at: string;
  by_name: string | null;
  values: Record<string, string>;
  error: string | null;
}

export interface CaseStatusSync {
  case_id: string;
  case_reference: string;
  external_employee_id: string | null;
  state: CaseSyncState;
  message: string;
  can_sync: boolean;
  mapping_version: number | null;
  /** Exactly what VerifyAI sends to Zoho for this case (nothing else is sent). */
  values: StatusValueRow[];
  last_push: StatusPush | null;
}

export interface StatusRunItem {
  case_id: string;
  case_reference: string;
  result: 'SENT' | 'FAILED';
  bgv_status: string | null;
  review_status: string | null;
  error: string | null;
}

export interface StatusRun {
  summary: { checked: number; sent: number; unchanged: number; failed: number; remaining: number };
  items: StatusRunItem[];
  stopped_early: boolean;
  message: string;
}

/** Zoho grants status updates only with one of these scopes. */
export function canUpdateZoho(scopes: string | null): boolean {
  const granted = new Set((scopes ?? '').split(/[\s,]+/));
  return granted.has('ZOHOPEOPLE.forms.UPDATE') || granted.has('ZOHOPEOPLE.forms.ALL');
}

export function useZohoStatusMapping() {
  return useQuery({ queryKey: [...KEY, 'status-mapping'], queryFn: ({ signal }) => apiFetch<StatusMapping>(`${BASE}/status-mapping`, { signal }) });
}

export function useSaveZohoStatusMapping() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: { fields: Record<string, string>; date_format: string }) =>
      apiFetch<StatusMapping>(`${BASE}/status-mapping`, { method: 'PUT', body }),
    onSuccess: (m) => {
      qc.setQueryData([...KEY, 'status-mapping'], m);
      void qc.invalidateQueries({ queryKey: [...KEY, 'case-status'] });
    },
  });
}

/** Send every Zoho-linked case whose status changed since it was last sent. */
export function useZohoStatusRun() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (limit?: number) => apiFetch<StatusRun>(`${BASE}/status-sync`, { method: 'POST', body: limit ? { limit } : {} }),
    onSettled: () => void qc.invalidateQueries({ queryKey: KEY }),
  });
}

export function useCaseZohoStatus(caseId: string, enabled = true) {
  return useQuery({
    queryKey: [...KEY, 'case-status', caseId],
    queryFn: ({ signal }) => apiFetch<CaseStatusSync>(`${BASE}/cases/${caseId}/status`, { signal }),
    enabled,
  });
}

export function useSyncCaseZohoStatus(caseId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (force: boolean) => apiFetch<CaseStatusSync>(`${BASE}/cases/${caseId}/status/sync`, { method: 'POST', body: { force } }),
    onSuccess: (v) => qc.setQueryData([...KEY, 'case-status', caseId], v),
    onError: () => void qc.invalidateQueries({ queryKey: [...KEY, 'case-status', caseId] }),
  });
}

// --- Milestone 11: Zoho People webhooks ------------------------------------------------------

export interface WebhookKey {
  active: boolean;
  /** Last 4 characters of the active secret (the secret itself is shown only once). */
  token_hint: string | null;
  created_at: string | null;
  created_by_name: string | null;
  last_used_at: string | null;
  header_name: string;
}

export interface WebhookSettings {
  key: WebhookKey;
  path: string;
  alias_path: string;
  method: 'POST';
  parameters: Array<{ name: string; required: boolean; help: string }>;
}

export type WebhookResult = 'CREATED' | 'UPDATED' | 'UNCHANGED' | 'SKIPPED' | 'NOT_FOUND' | 'DUPLICATE' | 'FAILED';

export interface WebhookEvent {
  id: string;
  received_at: string;
  event_type: string | null;
  external_employee_id: string | null;
  result: WebhookResult;
  candidate_id: string | null;
  candidate_code: string | null;
  error: string | null;
}

export function useWebhookSettings() {
  return useQuery({ queryKey: [...KEY, 'webhook'], queryFn: ({ signal }) => apiFetch<WebhookSettings>(`${BASE}/webhook-settings`, { signal }) });
}

export function useWebhookEvents(enabled = true) {
  return useQuery({
    queryKey: [...KEY, 'webhook-events'],
    queryFn: ({ signal }) => apiFetch<WebhookEvent[]>(`${BASE}/webhook-events`, { signal }),
    enabled,
  });
}

/** Create (or rotate) the webhook secret. The response is the only time the secret is shown. */
export function useIssueWebhookKey() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => apiFetch<{ token: string; key: WebhookKey }>(`${BASE}/webhook-key`, { method: 'POST' }),
    onSuccess: () => void qc.invalidateQueries({ queryKey: [...KEY, 'webhook'] }),
  });
}

export function useRevokeWebhookKey() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => apiFetch<WebhookKey>(`${BASE}/webhook-key/revoke`, { method: 'POST' }),
    onSuccess: () => void qc.invalidateQueries({ queryKey: [...KEY, 'webhook'] }),
  });
}
