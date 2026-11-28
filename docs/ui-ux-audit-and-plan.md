# VerifyAI - UI/UX audit, document-screening plan and Phase 1 scope

Prepared 2026-11-22 on branch `Version1`, before any Phase 1 change. All observations come from the
running application (synthetic demo tenant) and the source code. No candidate data was sent to any
external tool while preparing this document.

## 1. Current architecture

| Area | What exists today |
|---|---|
| Frontend | React 18.3 + TypeScript 5.7, Vite 6, React Router 6, TanStack Query 5, react-hook-form + zod |
| Styling | Tailwind CSS 3.4 with project design tokens (`frontend/tailwind.config.ts`); Inter via `@fontsource/inter` |
| Components | In-house design system (`frontend/src/design-system`) built on Radix UI primitives (dialog, dropdown, popover, tabs); Lucide icons only |
| Backend | Python 3.13, FastAPI, SQLAlchemy 2, Alembic (11 migrations), Pydantic 2 |
| Database | PostgreSQL 16 (local portable install), row-level security per tenant, least-privilege app role |
| Auth | Server-side staff sessions (cookie + CSRF), Argon2 passwords; separate case-scoped candidate sessions via single-use or reusable invitation links |
| Roles | ADMIN, HR_RECRUITER, BGV_ANALYST, AUDITOR (+ CANDIDATE portal). Permission-based API checks; UI hides what a role cannot use |
| Candidate workflow | Invitation (email or manual link) -> consent -> profile/employment/education -> uploads -> submit |
| Case workflow | DRAFT -> INVITED -> CONSENT_PENDING -> INFORMATION_PENDING -> DOCUMENTS_PENDING -> AI_PROCESSING -> EXTRACTION_REVIEW -> PRELIMINARY_REVIEW -> (CLARIFICATION_REQUIRED) -> ANALYST_REVIEW -> READY_FOR_AUTHORITATIVE_VERIFICATION / PRELIMINARY_REVIEW_COMPLETED; CANCELLED |
| Upload / storage | Type, size and content validation; AES-GCM encrypted files outside any web root; SHA-256 per version; versions are never overwritten; downloads only through authorised API routes |
| Malware scan | Pluggable scanner; development scanner only (production start-up refuses it) |
| AI / OCR | Mock AI provider (deterministic); PDF text layer via pypdf; local image OCR via RapidOCR (ONNX); extraction with grounding checks; human review of every extracted value |
| Comparison | Deterministic rules `prelim-rules-v1` (write-once runs and discrepancies), evidence matrix, human resolutions, versioned preliminary report with analyst approval |
| Reports | Reports list with charts, per-case preliminary report |
| Tests | Backend 730 (pytest, unit + integration on a disposable DB), frontend 187 (Vitest + Testing Library + axe), Playwright e2e suite |
| Docker | None. The project runs on local installs (Docker Desktop/WSL are not installed on the dev machine) |
| Environment | `VERIFYAI_*` variables (database URLs, cookie security, AI provider, notifier/SMTP, storage, encryption key, public app URL, invite expiry); secrets only in the git-ignored `backend/.env` |

## 2. UI/UX audit

Severity: H = blocks or slows daily work, M = noticeable friction, L = polish.

| Page | Main findings | Sev |
|---|---|---|
| Navigation (all pages) | Flat list of 9 items with no grouping. Three items (Documents, Preliminary Reviews, Discrepancies) open a "Not available yet" page - dead ends that make the product feel unfinished. No collapse option, no tooltips. | H |
| Dashboard | 9 metric tiles of equal weight (no hierarchy; the user cannot tell what needs action). Page is ~2,000 px tall. No "what should I do next". The queue card shows a large empty state for most users. "Oldest queued 5668 min" is hard to read. No outcome distribution, no recent reports, no reviewer activity. The document-quality list is long and unprioritised. | H |
| BGV Cases | ~3,400 px tall for 25 rows: the "Assigned to" column stacks four lines per row. No quick way to see cases needing attention; only one status dropdown; no outcome filter; no "assigned to me"; search placeholder is cut off; rows are not clickable (only the ID link). | H |
| Create BGV Case | Clear and short. Success has no toast; the user is redirected without confirmation. | L |
| Case Details | Improved recently (header, progress tracker, tabs). Still no Overview tab with "Requires attention"; actions are spread between header, Details tab and the More menu. | M |
| Candidates | Long table with similar density issues to Cases; no summary of candidates with incomplete submissions. | M |
| Candidate invitation / portal / consent / information / upload | Clear, single-purpose steps. Upload shows formats and size; processing stages after submission are not visible to the candidate. | M |
| Documents / Preliminary Reviews / Discrepancies (nav) | Placeholders only. | H |
| Document Analysis (extraction review) | Functional; dense; confidence labels already say "extraction confidence". | M |
| Evidence Matrix / AI Findings / Human Review | Functional inside the case; findings lack severity and a single place to act. | M |
| Preliminary Report | Complete content; long single page. | M |
| Reports | Good after the chart work; long table without paging controls at the top. | L |
| Administration (Users, Audit) | Two tabs on one page; deep links (/users, /audit) redirect to the first tab only. No Settings area. | M |
| Login | Clean. | - |

Cross-cutting:

* Shared patterns are duplicated per page (search boxes, filter rows, stat tiles, progress, empty states).
* No toast/success notifications after most actions (only inline alerts).
* Loading, empty and error states exist in most places; skeletons are used only in the case workspace.
* Accessibility is strong (axe checks in tests, skip link, focus styles, AA contrast). Keep it.
* Responsive: works, but long tables become long card stacks on phones.

## 3. Existing functionality to preserve

Everything listed in section 1, in particular: tenant isolation and RLS, permission checks, consent
gating, encrypted storage and versioning, write-once comparison and report records, the audit hash
chain, human-only decisions, the three preliminary outcomes, manual candidate links, the reports page
and all current routes (old URLs keep working).

## 4-7. Recommended free/open-source libraries (later phases)

Versions are the current stable lines known at planning time; each will be re-checked on PyPI/npm,
including license text and recent security advisories, before it is added (recorded in the phase report).

| Purpose | Library | Version line | License | Notes / compatibility |
|---|---|---|---|---|
| UI (Phase 1) | Existing Tailwind 3 + Radix + Lucide | already installed | MIT | **No new UI packages needed.** shadcn/ui is a pattern on top of Radix + Tailwind (what we already have); adding it, Material UI or Ant Design would create a competing system. Charts are built with plain SVG, so Recharts is not needed. |
| PDF structure, metadata, embedded images | pypdf (already used) + **pikepdf** | pypdf 5.x, pikepdf 9.x | BSD-3 / MPL-2.0 | **PyMuPDF is AGPL-3.0** (or paid commercial). Recommend pypdf + pikepdf, or PyMuPDF only after a licence decision. |
| Digital signatures | pyHanko (+ pyhanko-certvalidator) | 0.2x | MIT | Pure Python; validates with a locally configured trust store only. |
| OCR | RapidOCR on ONNX Runtime (already used) | 3.x | Apache-2.0 | Tesseract (Apache-2.0) is not installed here; it can be added as a second provider. PaddleOCR models are what RapidOCR runs. |
| Metadata | ExifTool (CLI, separate process) | 13.x | Perl Artistic / GPL | Not installed on this machine. Called as an external program; Pillow/pypdf give basic metadata without it. |
| Malware scan | ClamAV `clamd` (separate service) | 1.4 LTS | GPL-2.0 | Not installed; no Docker here. Talked to over its socket protocol (no GPL code linked). Missing scanner -> `MALWARE_SCAN_NOT_AVAILABLE`. |
| Image forensics | OpenCV (headless), scikit-image, Pillow, ImageHash, NumPy | 4.10 / 0.24 / 11 / 4.3 / 2.x | Apache-2.0 / BSD-3 / MIT-CMU / BSD-2 / BSD-3 | Pillow and NumPy are already present. |
| QR / barcode | zxing-cpp (Python bindings) | 2.x | Apache-2.0 | Preferred over pyzbar (needs the LGPL zbar DLL on Windows). |
| Local LLM (optional) | Ollama + Qwen2.5-7B-Instruct or Mistral-7B-Instruct | latest | MIT / Apache-2.0 | Needs ~8 GB free RAM and ~5 GB disk (4-bit). Llama 3.x and Gemma have custom licences with use restrictions - avoid unless approved. Feature must work without it (template wording exists today). |

## 8. Security risks

* Parsing untrusted files: PDF and image libraries have had CVEs. Run analysis in the worker with size, page and time limits; keep libraries pinned and patched; never execute embedded content.
* Decoded QR URLs must never be fetched or opened automatically.
* ExifTool and ClamAV run as external processes: pass file paths only, no shell, fixed arguments, timeouts.
* Forensic heatmaps are derived candidate data: store encrypted like documents and serve through authorised routes.
* Over-trust: every screen and report must say that automated findings are not verification (wording rules below).

## 9. Proposed database changes (Phase 3+, additive migrations only)

Existing tables already cover parts of this: `document_versions` (SHA-256, size, MIME, filename,
uploader), `document_analyses` (versioned `run_no`), `extracted_fields`, `field_reviews`,
`comparison_runs`, `discrepancies`, `discrepancy_resolutions`.

New tables proposed: `document_screening_runs` (one row per provider run: tool, version, config
version, timings, status, warnings, errors - never overwritten), `document_screening_findings`
(type, severity INFORMATIONAL/LOW/MEDIUM/HIGH, explanation, evidence, page, region, method,
limitations, recommended action), `document_signature_validations`, `document_reference_templates`
(+ versions), `document_template_comparisons`, `screening_finding_decisions` (reviewer actions,
versioned).

## 10. Proposed APIs (Phase 3+)

`GET /cases/{id}/documents/{doc}/screening` (latest + history), `POST .../screening/rerun`,
`GET .../screening/{run}/artifacts/{name}` (heatmap overlays, authorised),
`POST /cases/{id}/screening-findings/{finding}/decisions`, `GET/POST /reference-templates`.
Phase 1 only extends existing read endpoints (see below).

## 11. Proposed frontend changes

Phase 1 (this change): grouped, collapsible sidebar; shared components; dashboard redesign; BGV
Cases redesign; a real Human Review page replacing a placeholder. Later phases: Overview tab and
"Requires attention" in Case Details, document cards with processing stages, screening summary and
finding cards, side-by-side review workspace, report section.

## 12. Phases

As specified in the request (Phase 1 to 7). Each phase ends with tests, a run of the application, a
report and a stop for approval.

## Product-language rules (all phases)

Never show ORIGINAL, AUTHENTIC, GENUINE, VERIFIED, FAKE, FRAUDULENT, PASSED or FAILED as a document or
candidate conclusion. Screening uses NO_SUSPICIOUS_INDICATORS_DETECTED, SUSPICIOUS_INDICATORS_DETECTED,
MANUAL_REVIEW_REQUIRED, INSUFFICIENT_EVIDENCE, ANALYSIS_NOT_AVAILABLE and the DIGITAL_SIGNATURE_*
values; severity is never a fraud probability; confidence is shown only for a named technical task.

## Phase 1 scope (this change)

1. Grouped navigation: Dashboard / BGV Management / Document Intelligence / Administration; collapsible
   desktop sidebar with tooltips; role-based visibility; placeholders marked "Coming soon" instead of
   looking finished; Users and Audit Trail as direct deep links.
2. Shared components: StatCard (clickable metric), SearchInput, FilterBar, ProgressTracker, Skeleton,
   Toast, ConfirmDialog.
3. Dashboard: next actions for the signed-in role, six key metrics (total, processing, no mismatch,
   review required, incomplete, documents requiring review), cases requiring attention, recently
   updated cases, recent reports, outcome distribution, document analysis summary, recent reviewer
   activity. Real API values only.
4. BGV Cases: quick views (needs attention, with candidate, in review, completed), outcome filter,
   "assigned to me", compact rows, progress column, filters kept in the URL.
5. Human Review page: the analyst queues (real data) instead of a placeholder.

Backend changes in Phase 1 are additive and read-only (no migration): extra counts on
`GET /dashboard/summary`, `attention_cases` and `reviewer_activity` panels on
`GET /dashboard/overview`, and multi-value `status` plus `outcome` filters on `GET /cases`.
