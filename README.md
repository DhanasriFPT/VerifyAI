# VerifyAI

**AI-assisted preliminary background verification.**

VerifyAI collects candidate-provided information and evidence, reads and compares it, and
produces an evidence-linked *preliminary* review for human BGV analysts.

> **Product boundary.** VerifyAI does not replace government authorities, EPFO, employers,
> universities, police/courts or professional BGV providers. It never passes, fails, rejects or
> scores candidates, never labels documents fake or genuine, and never makes hiring decisions.
> The only preliminary outcomes are `NO_MISMATCH_DETECTED`, `REVIEW_REQUIRED` and `INCOMPLETE`
> (precedence: INCOMPLETE > REVIEW_REQUIRED > NO_MISMATCH_DETECTED).

## Repository layout

| Path        | Contents                                                                    |
| ----------- | --------------------------------------------------------------------------- |
| `backend/`  | FastAPI API, SQLAlchemy models, Alembic migrations, AI provider layer, tests |
| `frontend/` | React + TypeScript + Vite + Tailwind web app and design system               |
| `e2e/`      | Playwright end-to-end tests (run against the real API and UI)                |
| `scripts/`  | Developer helpers (local PostgreSQL start/stop)                              |

## Current scope (Milestone 1: foundation and UI design system)

- Staff sign-in/out with server-side sessions, CSRF protection, lockout and rate limiting.
- Roles `ADMIN`, `HR_RECRUITER`, `BGV_ANALYST`, `CANDIDATE`, `AUDITOR` with a server-side permission
  matrix (`backend/src/verifyai/modules/identity/permissions.py`). Every API route requires a session
  unless it is on the explicit public allowlist (`PUBLIC_ROUTES` in `main.py`).
- Tenant isolation in the API and in PostgreSQL row-level security.
- Append-only, hash-chained audit log.
- App shell: sidebar, top bar, breadcrumbs, notifications area, user menu, mobile navigation drawer.
- Dashboard: seven case metrics and analyst queues (`GET /api/v1/dashboard/summary`, `/queues`),
  backed by the minimal `candidates` / `bgv_cases` schema. Case creation and workflow arrive in
  Milestone 2; navigation areas not yet built show a "Not available yet" page (no mock data).
- Design system (`frontend/src/design-system/`): Button, Input, Select, Textarea, Checkbox,
  RadioGroup, Modal, Drawer, Tabs, Card, MetricCard, Badge, StatusBadge / PreliminaryStatusBadge
  (`NO_MISMATCH_DETECTED` green, `REVIEW_REQUIRED` amber, `INCOMPLETE` blue, `NOT_STARTED` grey),
  DataTable, EmptyState, LoadingState, ErrorState, FileUploader, Timeline, EvidenceCard,
  AIInsightCard.

## Milestone 2: candidate and preliminary BGV case management

- HR flow: create candidate -> create BGV case -> select required evidence -> assign analyst
  (and owning HR) -> send invitation. Pages: candidate list/details/create, case list/create/details
  with an activity timeline built from the audit log.
- Case statuses follow an explicit transition table (`modules/cases/domain.py`). Status changes
  happen only through named actions (invite, cancel); consequential statuses can only be set by a
  person. There is no generic "set status" API and no AI in this milestone.
- Writes require `cases:manage` and that the user is an administrator, the case's assigned HR or its
  creator. Analysts and auditors can read cases in their organization.
- Invitations are single-use links (only a SHA-256 digest is stored) that expire after
  `VERIFYAI_INVITATION_TTL_HOURS`. In development they are written to the git-ignored dev mailbox
  `backend/storage/dev-mailbox/` instead of being emailed. Candidate acceptance and consent arrive in
  the next milestone.
- Every create/assign/requirements/invite/cancel action, and every candidate/case detail view, is
  recorded in the audit log.

## Milestone 3: candidate portal, consent and document collection

- Candidate flow at `/candidate/invitation/<token>` -> `/candidate`: consent -> personal information ->
  employment history (multiple employers) -> education history -> documents -> submission. Status moves
  `INVITED -> CONSENT_PENDING -> INFORMATION_PENDING -> DOCUMENTS_PENDING -> AI_PROCESSING` (queued; no AI
  runs yet).
- The invitation token is single-use and sent in the request body (`POST /api/v1/candidate/invitations/accept`,
  the only new public route). It starts a case-scoped candidate session with its own cookies; staff and
  candidate sessions cannot be used in place of each other.
- Consent records store notice version, notice SHA-256, purpose, state, consent and withdrawal timestamps.
  The notice is versioned in `modules/candidate_portal/consent.py`. Nothing is collected without active
  consent, and a database trigger refuses `AI_PROCESSING` unless consent is active. Withdrawal stops
  collection and is shown on the staff case page.
- Never collected: passwords, OTPs, Aadhaar OTPs, bank PINs or portal credentials (all request models forbid
  unknown fields). The UAN is write-only, returned masked (`XXXXXXXX1234`) and never logged or audited.
- Uploads (PDF/PNG/JPG/JPEG, 10 MB): size, extension, declared MIME, file signature and PDF structure checks
  (password-protected and active-content PDFs refused), SHA-256, duplicate check, malware scan
  (`MalwareScanner` interface; the dev scanner only detects the EICAR test file and is refused in
  production), AES-256-GCM encryption at rest in write-once storage (`VERIFYAI_DOCUMENT_STORAGE_DIR`).
  Replacements are new immutable versions; originals are never overwritten or deleted.
- Staff: HR sees consent state and document metadata; analysts, auditors and administrators can also view
  candidate-provided details and download originals (`documents:read`). Uploads, rejections, listing,
  downloads and detail views are recorded in the audit log.
- Set `VERIFYAI_DOCUMENT_ENCRYPTION_KEY` (generate with `python -m verifyai.cli generate-document-key`).

## Milestone 4: AI document intelligence (preliminary, human-reviewed)

- After the candidate submits, each current document version is read: text extraction ("OCR")
  -> quality (`READABLE`, `LOW_QUALITY`, `UNREADABLE`, `INCOMPLETE`) -> classification (9 supported
  types, `OTHER`, `UNKNOWN`) -> field extraction with confidence. The case then moves to
  `EXTRACTION_REVIEW` (as the SYSTEM actor - AI output never decides status). Quality labels describe
  readability only; nothing is ever called genuine or fake.
- OCR: PDFs with a text layer are read with pypdf (full text per page, line bounding boxes, text
  confidence, language). **No image OCR engine is configured yet**: images and scanned PDFs are recorded
  as unreadable and go to human review; text is never guessed.
- Every extracted field has `field_name`, `value`, `normalized_value`, `confidence`, `page`,
  `evidence_text`, `bounding_box`, `model_version` and `review_status` (snake_case like the rest of the API).
  Every expected field is returned; a value whose evidence is not on the stated page is discarded (null).
  UAN/Aadhaar/PAN are masked before any text reaches the AI provider and in all API responses.
- AI runs through the provider-neutral gateway (`VERIFYAI_AI_PROVIDER=mock` = deterministic handlers in
  `modules/intelligence/mock_handlers.py`); prompts are versioned in `modules/intelligence/prompts.py`.
- Review page `/cases/:caseId/documents/:documentId/review`: document on the left (file + extracted text
  with the source line highlighted), fields on the right with Approve / Edit / Reject / Unavailable.
  Edit, Reject and Unavailable need a reason. Decisions require `reviews:manage` and the case's assigned
  analyst or an administrator, during `EXTRACTION_REVIEW` only. Each decision is appended to
  `field_reviews` (original AI value, corrected value, reviewer, reason, time); original AI output is
  write-once in the database.
- Processing runs in the API process after submission (`VERIFYAI_PROCESS_DOCUMENTS_INLINE=true`, default),
  via `POST /api/v1/cases/{id}/processing/run`, or with a worker: `python -m verifyai.cli process-documents`.
  Consent is re-checked before each document; without it the case returns to `DOCUMENTS_PENDING`.
- AI evaluation: `pytest -m ai_eval -s` runs the labelled synthetic set in `tests/ai_eval/` and writes
  `storage/ai-eval/report.json` (gates: accuracy, precision/recall, zero hallucinations, grounding).

## Milestone 5: preliminary comparison and discrepancy engine

- Deterministic rules (no AI) compare candidate-declared information with human-reviewed document
  values: case/whitespace/punctuation normalisation plus a small list of approved mappings
  (company suffixes, degree and designation abbreviations, month-precision dates). Anything else
  is a reviewable difference - there is no fuzzy matching.
- 18 discrepancy codes, each referencing its evidence (enforced in code and by a database CHECK);
  an evidence matrix per identity / employment / education section; outcome precedence
  `INCOMPLETE > REVIEW_REQUIRED > NO_MISMATCH_DETECTED`. Runs are write-once and versioned
  (`prelim-rules-v1`).

## Milestone 6: AI explanation, human review and preliminary report

- AI explains already-detected discrepancies from codes and source types only (no candidate
  values); output is policy-checked and falls back to standard wording if refused.
- Clarification requests reach the candidate through a new single-use link; candidates answer and
  may add evidence. Analysts record one of seven resolution types with a note (versioned history).
- The preliminary report (14 sections and the mandatory disclaimer) requires analyst approval,
  which sets the outcome and hands the case over for authoritative verification.

## Milestone 7: case assistant, final dashboard, hardening and demo

- **Case assistant** (`/assistant`, `/cases/{id}/assistant`): case-scoped retrieval over one case's
  evidence after authentication -> organisation -> role (`assistant:use`) -> case permission
  (assigned analyst or admin). Every claim cites retrieved evidence; otherwise the answer is
  "The requested evidence is not available." Hiring and judgement questions are refused.
- **Dashboard**: nine case metrics plus recent cases, analyst queues, document quality issues,
  open discrepancies and processing status (each panel gated by permission).
- **Demo data**: `python -m verifyai.cli seed-demo-scenarios` runs the requirements document's
  synthetic Candidate A, Ananya Rao (`NO_MISMATCH_DETECTED`), and Candidate B, Rahul Mehta
  (`REVIEW_REQUIRED`), through the real pipeline, plus Candidate C, Divya Krishnan, whose
  documents are all photos and scans read with OCR; every demo document states
  "DEMO / SYNTHETIC DOCUMENT". `export-demo-documents` writes the files to
  `backend/storage/demo-documents/` for uploading by hand.
- **OCR**: photos, scans and scanned PDFs are read locally with RapidOCR (PaddleOCR models on
  ONNX Runtime); documents never leave the server (`VERIFYAI_IMAGE_OCR=rapidocr|none`).
- **Production adapters**: ClamAV (`VERIFYAI_MALWARE_SCANNER=clamd`) and SMTP
  (`VERIFYAI_NOTIFIER=smtp`); production start-up refuses the development scanner and mailbox.
- **Deployment**: see [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md), including what is still required
  before go-live (real AI provider, MFA/SSO, retention workflow).

## Organization registration, staff accounts and password reset

- **Register organization** (`/register`, `POST /api/v1/auth/register-organization`): organization
  name, company domain, admin name, work email (must be on the company domain) and password. The
  first user of a new organization always becomes its `ADMIN`; the request cannot carry a role.
  A domain can be registered once.
- **Roles**: `ADMIN`, `HR_RECRUITER` (the "HR" role), `BGV_ANALYST`, `AUDITOR`, `CANDIDATE`.
  Candidates never get staff accounts: they use the case-scoped invitation link and can only reach
  their own consent, details and document upload for that one case.
- **Administration > Users** (ADMIN only, `users:manage`): invite HR (or analyst/auditor) users,
  resend an invitation, disable/enable accounts. Disabling signs the user out immediately.
  Administrators cannot disable themselves; ADMIN cannot be granted by invitation.
- **Invitation and reset links** (`/activate-account#token=...`, `/reset-password#token=...`):
  single-use and expiring (`VERIFYAI_STAFF_INVITATION_TTL_HOURS`, default 72;
  `VERIFYAI_PASSWORD_RESET_TTL_MINUTES`, default 30). The token is in the URL fragment, sent only in
  a request body, and stored only as a SHA-256 digest (`user_action_tokens`). A password reset
  revokes the user's other sessions. "Forgot password" answers the same way for every email.
- Organization isolation is enforced by PostgreSQL row-level security on every tenant table,
  including the new token table. Migration: `0010_staff_access`.

## Prerequisites

- Python 3.12+ and Node.js 20+
- PostgreSQL 16 on `localhost:5432` (see [Local database](#local-database))
- Microsoft Edge or Chrome for Playwright (uses the installed browser; set `PW_CHANNEL=chrome` for Chrome)

## Local database

Development uses a local PostgreSQL 16 (Docker is not required). Two roles keep runtime access
least-privileged:

| Role                | Purpose                                                                     |
| ------------------- | --------------------------------------------------------------------------- |
| `verifyai_migrator` | Owns the schema. Used only by Alembic and the dev seed command.             |
| `verifyai_app`      | Runtime API role. Data access only, subject to row-level security (RLS).    |

Databases: `verifyai_dev` (development) and `verifyai_test` (disposable, used by pytest).

One-time setup as the PostgreSQL superuser (replace the passwords; never commit them):

```sql
CREATE ROLE verifyai_migrator LOGIN PASSWORD '...' NOSUPERUSER NOCREATEROLE NOBYPASSRLS;
CREATE ROLE verifyai_app LOGIN PASSWORD '...' NOSUPERUSER NOCREATEROLE NOCREATEDB NOBYPASSRLS;
CREATE DATABASE verifyai_dev OWNER verifyai_migrator;
CREATE DATABASE verifyai_test OWNER verifyai_migrator;
-- then, in each database:
ALTER SCHEMA public OWNER TO verifyai_migrator;
REVOKE ALL ON SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO verifyai_app;
```

If you run a portable PostgreSQL build on Windows, `scripts/dev-db.ps1 start|stop|status` starts
it detached (override paths with `VERIFYAI_PG_BIN` / `VERIFYAI_PG_DATA`).

## Backend

```powershell
cd backend
python -m venv .venv
.venv\Scripts\python -m pip install -e ".[dev]"
copy .env.example .env        # then fill in the connection strings and seed password
.venv\Scripts\alembic upgrade head
.venv\Scripts\python -m verifyai.cli seed-dev     # synthetic demo tenants/users (idempotent)
.venv\Scripts\python -m uvicorn verifyai.main:create_app --factory --app-dir src --reload --port 8000
```

API docs (non-production only): http://127.0.0.1:8000/api/v1/docs

Quality gates:

```powershell
.venv\Scripts\ruff check src tests alembic
.venv\Scripts\ruff format --check src tests alembic
.venv\Scripts\mypy                      # strict
.venv\Scripts\alembic check             # models and migrations agree
.venv\Scripts\python -m pytest          # unit + integration (needs verifyai_test)
```

## Frontend

```powershell
cd frontend
npm install
npm run dev          # http://127.0.0.1:5173 (proxies /api to the backend)
npm run typecheck; npm run lint; npm test; npm run build
```

## End-to-end tests

With PostgreSQL running (the backend and frontend dev servers are started automatically):

```powershell
cd e2e
npm install
npx playwright test
```

## Demo accounts (synthetic)

`seed-dev` creates two synthetic tenants, `demo-a` and `demo-b`, each with
`admin@`, `hr@`, `analyst@` and `auditor@<tenant>.example.com`. The password is the
`VERIFYAI_SEED_PASSWORD` value from `backend/.env`. No real candidate data is ever used.

## Security notes

- Secrets live only in environment variables / `backend/.env` (git-ignored).
- Sessions are server-side; cookies are `HttpOnly`, `SameSite=Strict` (and `Secure` outside local
  http). Unsafe requests require the `X-CSRF-Token` header.
- Tenant isolation is enforced in the API and again by PostgreSQL row-level security.
- The audit log is append-only (database triggers) and hash-chained per organization; use
  *Audit log -> Verify integrity* or `GET /api/v1/audit-logs/verify`.
- Logs are structured JSON with request IDs; identifiers (UAN/Aadhaar/PAN), emails and secrets are
  masked or redacted.
- Migrations are additive; destructive downgrades refuse to run unless
  `VERIFYAI_ALLOW_DESTRUCTIVE_DOWNGRADE=1` is set on a disposable database.

## VerifyAI Assistant (chat)

"Ask VerifyAI" answers questions about cases and quotes approved guides, per role and with sources.
It works without an AI model. See [docs/verifyai-assistant.md](docs/verifyai-assistant.md).

## AI layer

Business code depends only on the `AIProvider` interface and `AIGateway`
(`backend/src/verifyai/ai/`). `VERIFYAI_AI_PROVIDER=mock` (default) uses the deterministic,
offline `MockAIProvider`; a vendor-backed `RealAIProvider` will be added after the core
workflow is stable. The gateway validates every response against a schema and blocks prohibited
language (pass/fail, fraud, fake, rejection, hiring, risk scores, "verified").
