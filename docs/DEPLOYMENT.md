# VerifyAI deployment guide

VerifyAI is an AI-assisted **preliminary** background-verification tool. It never makes hiring
decisions or claims authoritative verification. Only three preliminary outcomes exist:
`NO_MISMATCH_DETECTED`, `REVIEW_REQUIRED`, `INCOMPLETE`.

This guide covers what to install, how to configure and run each component, how to operate it
safely, and what must still be added before a production go-live.

---

## 1. Readiness at a glance

| Area | Status |
| --- | --- |
| Staff portal, candidate portal, case workflow, audit log | Ready |
| Document storage (AES-256-GCM, write-once versions) | Ready (local filesystem volume) |
| Document reading, comparison rules, explanations, assistant | Ready with the **deterministic mock AI** |
| Malware scanning | Ready: ClamAV adapter (`VERIFYAI_MALWARE_SCANNER=clamd`). **Requires a ClamAV daemon** (not validated against a live clamd in this repository; tested with a protocol fake) |
| Email delivery (invitations, clarification links) | Ready: SMTP adapter (`VERIFYAI_NOTIFIER=smtp`, STARTTLS/TLS). **Requires a mail server/provider** (tested with a protocol fake) |
| Vendor-backed AI (`VERIFYAI_AI_PROVIDER=real`) | **Blocker for real documents** - not implemented; production start-up refuses it |
| Image OCR (photos, scans, scanned PDFs) | Ready: local RapidOCR (PaddleOCR models on ONNX Runtime, CPU). Documents never leave the server. Accuracy on real-world documents still needs evaluation; image quality (blur, crop) is judged from recognition confidence only |
| MFA / SSO, retention and deletion workflow | **Required before go-live** - not implemented |
| Rate limiting, object storage | In-process limits (run **one API process**); documents on an encrypted local volume, streamed only to authorised users (no signed URLs) |

The application deliberately **fails fast**: with `VERIFYAI_ENVIRONMENT=production` it refuses to
start unless the ClamAV scanner and SMTP delivery are configured (plain SMTP is refused), and it
refuses the unimplemented real-AI provider.

---

## 2. Components

```
Browser ──HTTPS──> Reverse proxy (TLS, static SPA, /api proxy)
                     ├── /            -> frontend/dist (static files, SPA fallback to index.html)
                     └── /api/v1/...  -> FastAPI app (uvicorn)  ──> PostgreSQL 16 (RLS)
                                             │                 └─> Document storage volume (encrypted)
                                             └── optional worker: `verifyai.cli process-documents`
```

| Component | Technology |
| --- | --- |
| API | Python 3.12, FastAPI, SQLAlchemy 2, Alembic |
| Database | PostgreSQL 16 with row-level security |
| Frontend | React 18 + TypeScript, built with Vite to static files |
| Document storage | Encrypted files on a mounted volume (`VERIFYAI_DOCUMENT_STORAGE_DIR`) |

---

## 3. Prerequisites

- Windows hosts: the Microsoft Visual C++ 2015-2022 runtime (x64), needed by ONNX Runtime for OCR.

- Python 3.12+, Node.js 20+ (build only), PostgreSQL 16.
- A reverse proxy that terminates TLS (nginx, Caddy, IIS/ARR, a cloud load balancer).
- A secrets store for environment variables (never commit secrets; `backend/.env` is git-ignored).
- A persistent, backed-up volume for encrypted documents.

---

## 4. Configuration reference

All settings are environment variables prefixed `VERIFYAI_` (see `backend/src/verifyai/core/config.py`
and `backend/.env.example`).

| Variable | Required | Default | Notes |
| --- | --- | --- | --- |
| `ENVIRONMENT` | yes | `development` | `development`, `test` or `production` (enables production guards) |
| `DATABASE_URL` | yes | - | Runtime role `verifyai_app` (DML only, subject to RLS) |
| `MIGRATION_DATABASE_URL` | for migrations/seed | - | Schema owner `verifyai_migrator`; not needed by the running API |
| `COOKIE_SECURE` | yes | `true` | Must be `true` in production (enforced) |
| `PUBLIC_APP_URL` | yes | `http://127.0.0.1:5173` | Base URL used in candidate links |
| `DOCUMENT_ENCRYPTION_KEY` | yes | - | 32 random bytes, URL-safe base64: `python -m verifyai.cli generate-document-key` |
| `DOCUMENT_STORAGE_DIR` | yes | `storage/documents` | Persistent volume path |
| `DOCUMENT_MAX_BYTES` | no | 10 MB | Max upload size (1 KB - 25 MB) |
| `DOCUMENTS_PER_CASE_LIMIT` / `VERSIONS_PER_DOCUMENT_LIMIT` | no | 40 / 10 | Abuse limits |
| `PROCESS_DOCUMENTS_INLINE` | no | `true` | `false` = run the worker instead (section 7) |
| `AI_PROVIDER` | no | `mock` | `mock` only, for now |
| `IMAGE_OCR` | no | `rapidocr` | `rapidocr` (local OCR for PNG/JPEG and scanned PDFs) or `none` |
| `NOTIFIER` | yes | `file` | `smtp` in production (enforced); `file` = dev mailbox folder (**Email mode: DEVELOPMENT** - nothing is delivered; inspect with `python -m verifyai.cli dev-mailbox`), `memory` = tests. Any SMTP relay works: Microsoft 365, SendGrid, Amazon SES, Mailgun, or Mailpit locally (`SMTP_SECURITY=none`, port 1025) |
| `SMTP_HOST` / `SMTP_PORT` / `SMTP_FROM` | production | - / 587 / - | Required with `smtp` |
| `SMTP_SECURITY` | no | `starttls` | `starttls` or `ssl`; `none` is refused in production |
| `SMTP_USERNAME` / `SMTP_PASSWORD` | if the server needs auth | - | Secret; store in the secrets store |
| `MALWARE_SCANNER` | yes | `dev` | `clamd` in production (enforced); `dev` detects the EICAR test file only |
| `CLAMD_HOST` / `CLAMD_PORT` / `CLAMD_TIMEOUT_SECONDS` | with `clamd` | 127.0.0.1 / 3310 / 60 | Uploads are refused (HTTP 503) if clamd is unreachable or unclear (fail closed) |
| `SESSION_IDLE_TIMEOUT_MINUTES` / `SESSION_ABSOLUTE_TIMEOUT_HOURS` | no | 30 / 8 | Staff sessions |
| `CANDIDATE_SESSION_*` | no | 30 min / 12 h | Candidate sessions |
| `INVITATION_TTL_HOURS` | no | 72 | Single-use invitation and clarification links |
| `PUBLIC_APP_URL` | yes | `http://127.0.0.1:5173` | Base URL used in invitation links (`/candidate/invitation/{token}`) |
| `LOGIN_MAX_FAILURES` / `LOGIN_LOCKOUT_MINUTES` | no | 5 / 15 | Per-account lockout (database) |
| `LOGIN_IP_MAX_ATTEMPTS` / `LOGIN_IP_WINDOW_SECONDS` | no | 20 / 300 | Per-IP limiter (in-process) |
| `ASSISTANT_MAX_QUESTIONS` / `ASSISTANT_WINDOW_SECONDS` | no | 30 / 300 | Case assistant per-user limiter |
| `CHAT_*` | no | see [verifyai-assistant.md](verifyai-assistant.md) | VerifyAI Assistant: limits, guides and the optional local model (off by default) |
| `LOG_LEVEL` / `LOG_JSON` | no | `INFO` / `true` | Structured JSON logs with request ids; identifiers are masked |
| `SEED_PASSWORD` | demo only | - | Password for synthetic demo users (min 12 characters) |

---

## 5. Database

Create two roles and the database once, as the PostgreSQL superuser (use generated passwords):

```sql
CREATE ROLE verifyai_migrator LOGIN PASSWORD '...' NOSUPERUSER NOCREATEROLE NOBYPASSRLS;
CREATE ROLE verifyai_app      LOGIN PASSWORD '...' NOSUPERUSER NOCREATEROLE NOCREATEDB NOBYPASSRLS;
CREATE DATABASE verifyai OWNER verifyai_migrator;
\c verifyai
ALTER SCHEMA public OWNER TO verifyai_migrator;
REVOKE ALL ON SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO verifyai_app;
```

Apply migrations with the migration role (never with the runtime role):

```bash
cd backend
VERIFYAI_MIGRATION_DATABASE_URL=... alembic upgrade head
alembic check            # models and migrations agree
```

Migrations are **additive only**. Every table holding evidence, AI output, review decisions,
reports, assistant answers and audit events is write-once (database triggers) and tenant-isolated
(RLS). Downgrades that would drop data refuse to run unless
`VERIFYAI_ALLOW_DESTRUCTIVE_DOWNGRADE=1` is set - only ever on a disposable copy.

Current head: `0008_case_assistant`.

---

## 6. Secrets and keys

- Keep `DATABASE_URL`, `MIGRATION_DATABASE_URL`, `DOCUMENT_ENCRYPTION_KEY` and `SEED_PASSWORD` in
  the secrets store; inject them as environment variables.
- **Back up the document encryption key separately from the documents.** Without it, stored
  documents cannot be read; with it and the files, they can. Each stored file records its key id.
- Never place real secrets in `.env.example`, docs, tickets or logs.

---

## 7. Build and run

### API

```bash
cd backend
python -m venv .venv && .venv/bin/pip install -e .
.venv/bin/uvicorn verifyai.main:create_app --factory --app-dir src --host 127.0.0.1 --port 8000 \
    --proxy-headers --forwarded-allow-ips="<proxy address>"
```

- Run **one** API process until a shared rate-limit store exists (login, invitation and assistant
  limiters are in-process).
- Health: `GET /api/v1/health` (liveness) and `GET /api/v1/health/ready` (database reachable).
- API docs (`/api/v1/docs`, `/api/v1/openapi.json`) are disabled in production.
- Security headers are set by the API (`nosniff`, `DENY` framing, `no-referrer`, strict CSP for
  API responses, HSTS when cookies are secure).

### Document processing

With `PROCESS_DOCUMENTS_INLINE=true` (default) documents are read right after the candidate
submits. To use a worker instead, set it to `false` and run on a schedule (e.g. every minute):

```bash
.venv/bin/python -m verifyai.cli process-documents
```

Consent is re-checked before each document. Processing never decides a case; it always hands the
case to human review.

### Frontend

```bash
cd frontend
npm ci
npm run typecheck && npm run lint && npm test
npm run build          # -> frontend/dist
```

Serve `frontend/dist` as static files with an SPA fallback, and proxy `/api/` to the API on the
same origin (cookies are `SameSite=Strict`; the frontend calls `/api/v1` relative to its origin).

Example nginx server block:

```nginx
server {
    listen 443 ssl http2;
    server_name verifyai.example.com;
    # ssl_certificate ...; ssl_certificate_key ...;
    client_max_body_size 26m;                       # above VERIFYAI_DOCUMENT_MAX_BYTES

    root /srv/verifyai/frontend/dist;
    location /api/ {
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto https;
    }
    location / {
        try_files $uri /index.html;
        add_header Content-Security-Policy "default-src 'self'; img-src 'self' data: blob:; frame-src 'self' blob:; object-src 'none'; base-uri 'none'; frame-ancestors 'none'" always;
        add_header X-Content-Type-Options nosniff always;
        add_header Referrer-Policy no-referrer always;
    }
}
```

---

## 8. Demo environment (synthetic data only)

Never run these in production (both commands refuse when `ENVIRONMENT=production`).

```bash
cd backend
.venv/bin/python -m verifyai.cli seed-dev               # demo tenants A and B, staff users, sample cases
.venv/bin/python -m verifyai.cli seed-demo-scenarios    # Candidates A, B and C, end to end
.venv/bin/python -m verifyai.cli export-demo-documents  # files for uploading by hand (storage/demo-documents)
```

`seed-demo-scenarios` drives the real API in-process (invitation, consent, uploads, automated
reading, analyst approval of every extracted value, comparison). It needs the development
dependencies (`pip install -e ".[dev]"`). Result:

| Candidate | Declared | Documents | Preliminary outcome |
| --- | --- | --- | --- |
| A - Ananya Rao | BluePeak Software, QA Engineer, Jun 2022 - Oct 2025; B.Tech Computer Science 2022 | Experience letter, relieving letter, payslip (Sep 2025), degree certificate and two marksheets - all match (employer shown as BluePeak Software Pvt Ltd: a normalized match) | `NO_MISMATCH_DETECTED` |
| B - Rahul Mehta | ABC Technologies, Senior QA Engineer, Jan 2022 - Dec 2024, employee ID EMP1234 | Letter and UAN evidence: ABC Technologies Pvt. Ltd. (normalized match), EMP1234, QA Engineer, Mar 2022 - Nov 2024 | `REVIEW_REQUIRED` with `DESIGNATION_MISMATCH`, `EMPLOYMENT_START_DATE_MISMATCH`, `EMPLOYMENT_END_DATE_MISMATCH` (plus `UAN_PERIOD_MISMATCH` for the UAN evidence) |
| C - Divya Krishnan | Northwind Analytics, Data Analyst, Aug 2021 - Mar 2025 | **All images**: experience letter as a phone photo (PNG), relieving letter as a scanned PDF without a text layer, payslip and degree certificate as JPEG scans - read with OCR, all match | `NO_MISMATCH_DETECTED` |

`seed-dev` also creates status-only sample cases (no documents) so every dashboard metric and
queue has data; those are not end-to-end demo cases. Earlier versions gave two of them the demo
candidates' names - `seed-dev` renames such document-less shells (Anika Sen, Ravi Kapoor) in place.
A Candidate A case created by an earlier scenario version (different evidence set) is renamed to
"Demo A (earlier version)"; its stored documents are kept unchanged.

Every demo document carries **DEMO / SYNTHETIC DOCUMENT** at the top and bottom of each page.
Demo staff logins: `admin@`, `hr@`, `analyst@`, `auditor@demo-a.example.com` (and `demo-b`), password
`VERIFYAI_SEED_PASSWORD`.

---

## 9. Operations

| Task | How |
| --- | --- |
| Upgrade | Back up (below) -> deploy code -> `alembic upgrade head` -> restart API -> check `/health/ready` |
| Backups | PostgreSQL (`pg_dump` / PITR), the document storage volume, and the encryption key - kept separately |
| Restore test | Quarterly: restore DB + volume to a staging host and open a known document |
| Audit integrity | Administration -> Audit log -> *Verify integrity*, or `GET /api/v1/audit-logs/verify` |
| Logs | JSON on stdout; ship to your log platform. Identifiers, emails and secrets are masked; question, note and response text never enter logs or audit details |
| Monitoring | Alert on `/health/ready` failures, 5xx rate, `processing.failed` audit events, cases queued for processing for more than 15 minutes (dashboard: *Processing status*) |
| Candidate data rights | Consent withdrawal is recorded and stops processing; records are never deleted by the application |

---

## 10. Security checklist before go-live

- [ ] `VERIFYAI_ENVIRONMENT=production`, `COOKIE_SECURE=true`, HTTPS only, HSTS at the proxy.
- [ ] Runtime uses `verifyai_app` (no schema ownership, `NOBYPASSRLS`); migrations use `verifyai_migrator`.
- [ ] ClamAV daemon reachable (`VERIFYAI_MALWARE_SCANNER=clamd`); upload of the EICAR test file is rejected.
- [ ] SMTP provider configured (`VERIFYAI_NOTIFIER=smtp`, TLS); a test invitation is received.
- [ ] OCR evaluated on representative (consented, de-identified) real documents; a real AI provider for extraction (not yet implemented).
- [ ] MFA/SSO and a retention/deletion workflow (not yet implemented).
- [ ] Document encryption key generated, stored in the secrets store and backed up separately.
- [ ] Single API process, or a shared store for rate limits.
- [ ] Demo seed commands not run; no synthetic tenants in the production database.
- [ ] Backups and a restore test completed.
- [ ] Accessibility, authorization, tenant-isolation, prompt-injection and PII tests green (section 11).

---

## 11. Verification suite

```bash
cd backend && ruff check src tests alembic && ruff format --check src tests alembic && mypy && pytest
pytest -m ai_eval -s                       # AI evaluation gates (document intelligence)
cd ../frontend && npm run typecheck && npm run lint && npm test && npm run build
cd ../e2e && npx playwright test           # end to end, incl. axe WCAG 2.2 AA checks
```

The suite covers tenant isolation, role and case authorization (including the assistant's
security chain), prompt injection (documents, clarification responses, questions), malicious
uploads (malware signature, active PDF content, encrypted PDFs, spoofed types, disallowed
extensions), PII and UAN masking across API responses and logs, WCAG AA contrast of the design
tokens, and latency budgets for the dashboard, review, report and assistant endpoints.
