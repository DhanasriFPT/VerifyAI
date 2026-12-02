# Zoho People integration – setup

VerifyAI can use your organisation's **own** Zoho People account as the source of employee and
candidate records. Results that VerifyAI sends back are *AI-Assisted Preliminary BGV Results*
after human review – never an official verification. No paid BGV service, verification API or
government system is involved.

## 1. Register VerifyAI in the Zoho API Console

1. Sign in to the Zoho API Console of your Zoho account (the console is in the same data centre
   as your account, for example `api-console.zoho.in` for India).
2. Add a client of type **Server-based Applications**.
3. Homepage URL: the address of your VerifyAI web app.
4. Authorized Redirect URI: `<VerifyAI web app>/integrations/zoho/callback`
   (local development: `http://127.0.0.1:5193/integrations/zoho/callback`).
   The redirect goes to the web app page, not to the API: VerifyAI's session cookie is
   `SameSite=Strict`, so the page posts the one-time code to the API itself.
5. Copy the Client ID and Client Secret.

## 2. Configure the server (`backend/.env`, never committed)

| Variable | Example | Notes |
|---|---|---|
| `ZOHO_CLIENT_ID` | `1000.XXXX` | required |
| `ZOHO_CLIENT_SECRET` | – | required; secret |
| `ZOHO_REDIRECT_URI` | `http://127.0.0.1:5193/integrations/zoho/callback` | must match the console exactly |
| `ZOHO_ACCOUNTS_URL` | `https://accounts.zoho.in` | your data centre (`.com`, `.eu`, `.in`, `.com.au`, `.jp`, …) |
| `ZOHO_API_BASE_URL` | `https://people.zoho.in` | Zoho People host of the same data centre |
| `ZOHO_SCOPES` | `ZOHOPEOPLE.forms.READ` | default; status sync later needs `ZOHOPEOPLE.forms.UPDATE` |
| `ZOHO_REFRESH_TOKEN` | – | optional: connect without the browser flow (e.g. a Self Client token). Read from the environment on each use; never stored in the database |

`VERIFYAI_ZOHO_*` names are accepted as well. Restart the backend after changing them.

## 3. Connect

Administration → **Integrations** → **Zoho People** → **Connect**. Approve access in Zoho; you
return to VerifyAI and the status shows **Connected**. Select **Test connection** to check that
VerifyAI can read employee records.

## 4. Confirm the field mapping (Administrator)

Zoho People field names differ between organisations, so VerifyAI never assumes them. On the
Zoho People page, **Field mapping** shows which Zoho field fills each VerifyAI candidate field.
The first time, the names are only *suggestions* from Zoho's documented sample record
(`EmployeeID`, `FirstName`, `LastName`, `EmailID`, `Mobile`, `Department`, `Designation`,
`Dateofjoining`, `Employeestatus`).

1. Select **Edit mapping** → **Load field names from Zoho** (reads field *names*, never values,
   from a few records) and pick the right name for each field.
2. Choose the date format your Zoho account uses (for example `dd-MMM-yyyy`).
3. **Save mapping**. Each save is a new, audited version; earlier versions are kept.

Required: Zoho employee ID, email, and either the full name or the first name.

## 5. Import employees (HR)

**Candidates → Import from Zoho** reads one page of employees (50 at a time, or an exact search
by email or Zoho employee ID) and shows what importing each one would do:

* **New candidate** – no candidate yet; one will be created.
* **Already imported** – linked to a candidate by its Zoho employee ID; importing again updates
  that candidate (never creates a second one).
* **Same email in VerifyAI** – a candidate with the same email exists but is not linked yet.
* **Cannot be imported** – e.g. missing or invalid email, missing employee ID or name, the same
  email/ID twice on the page, or the email belongs to a candidate already linked to another Zoho
  employee. An unreadable joining date is only a warning (left empty).

Select employees and choose **Import selected**. VerifyAI reads the same page from Zoho again
(it never uses data sent by the browser) and, for each selected employee:

1. **Linked by Zoho employee ID** → updates the allowed fields: name, phone, position (from
   designation), department, location and joining date. Empty Zoho values never blank a field.
2. **Same email, not linked** → links the existing candidate, but only if you ticked **Link
   them to the existing candidates** in the confirmation; otherwise the employee is skipped.
3. **Otherwise** → creates a new candidate.

An import never changes a candidate's email (it is the candidate's portal sign-in) or deletes
anything. Links are stored in `external_candidate_mappings`, unique per organisation and Zoho
employee ID and per candidate, so the database itself refuses duplicates. Each created, linked or
updated candidate is audited (codes and field names only); the sync history keeps counts only.
The candidate list shows the Zoho employee ID and the last sync date.

## 6. Start a preliminary BGV case (HR)

Imported candidates use the **same** case workflow as every other candidate – there is no
separate Zoho workflow. Start it from the import result (**Start preliminary BGV**), from the
candidate's page (**Create BGV case**) or from **BGV Cases → Create case**.

* The case form shows that the candidate was imported from Zoho People (employee ID and last
  sync date) and always lists the pre-selected candidate.
* If the candidate already has an open case, the form shows it and asks you to confirm before
  creating another one.
* The case page shows the Zoho People employee ID under *Candidate information*.
* The audit entry for the new case records `candidate_source` (`ZOHO_PEOPLE` or `VERIFYAI`).

From here the case continues exactly as before: evidence selection, candidate invitation and the
candidate portal.

## 7. Candidate portal: review, information and documents (candidate)

The candidate opens the secure, single-use, time-limited invitation link and works through the
existing portal: consent → personal information → employment → education → documents → submit
for preliminary verification. Nothing in this flow is specific to Zoho.

**Details on file.** At the top of *Personal information* the candidate sees the details HR holds
about them (name, email, phone, position, department, location, joining date) and, for imported
candidates, that they come from the organisation's HR system (Zoho People). The Zoho employee ID
is not shown. The candidate can:

* select **These details are correct**, or
* select **Something is wrong** and write a short note (up to 1,000 characters) for HR.

This step is optional and does not block the rest of the portal. Answers are append-only
(`candidate_record_reviews`); the latest one is shown to HR and analysts on the case's *Candidate
Details* tab. The audit trail records only whether the candidate confirmed and the note's length,
never the note itself. The personal-information form starts with the name and phone on file;
the candidate checks and saves them. After submission the answer can no longer be changed.

## 8. Reading and extracting the documents (automatic, then analyst review)

After the candidate submits, VerifyAI's existing pipeline processes every document **on the
VerifyAI server** – Zoho-sourced cases are processed exactly like any other case, and documents
are never sent to Zoho or any paid service:

1. **Text reading (OCR)** – PDFs with a text layer are read directly (pypdf); scans and photos are
   read with RapidOCR (PaddleOCR models running locally on ONNX Runtime), or a locally installed
   Tesseract if configured (`VERIFYAI_IMAGE_OCR`). Each line keeps its page, position and a
   text-confidence value.
2. **Extraction** – structured fields per document type, each with a value, a normalised value,
   a confidence, the page and the source line:

   | Document | Fields |
   |---|---|
   | Identity document | name, date of birth, document type, document number (masked) |
   | Experience / relieving / offer letter | name, employer, employee ID, designation, start date, end date, issue date |
   | Payslip | name, employer, employee ID, designation, pay period |
   | Degree certificate / marksheet | name, university, institution, degree, specialisation, registration number, graduation year |
   | Resume | name, date of birth, **most recent** employer, designation, start and end date, and the **first** education entry (degree, university/institution, graduation year) |

3. **Human review** – every case then waits in *Extraction review*: an analyst approves, edits
   or rejects each value before any comparison is relied on.

**How extraction works today.** The configured provider is the built-in, **rule-based**
extractor (`VERIFYAI_AI_PROVIDER=mock`): it reads labelled lines ("Date of Joining: …"), a few
fixed sentence patterns, and – for resumes – the first entry of the *Experience* and *Education*
sections. It never infers: a value is returned only when it is clearly present, otherwise the
field stays empty. Resume values get a lower confidence (0.65) than labelled letters (0.95),
because resumes are free-form. Dates without a month ("2019 – 2023") are not treated as dates.
No machine-learning language model is used; a local, free model could be added later behind the
same interface, but that is not part of this integration.

Note: extraction review can only be completed once every extracted value has a decision, so a
resume adds up to nine values for the analyst to approve, edit or reject.

## 9. Document consistency check (automatic, after extraction review)

When the analyst completes extraction review, VerifyAI's deterministic comparison rules
(`prelim-rules-v2`, no AI) compare the **reviewed** values with what the candidate declared and
across documents. This is a *document consistency check*: it never says a document, employer or
university is genuine, fake or officially verified – only what differs, and that human review
is required.

| Area | Sources compared | Differences reported |
|---|---|---|
| Identity | declared profile, identity document, letters, certificates, resume | name mismatch, **name variation** (an initial or word order only, e.g. "Priya Sharma" / "Priya S Sharma"), date of birth |
| Employment | declared history, experience / relieving / offer letters, payslips, UAN evidence, **resume** | employer, employee ID, designation, start date, end date, overlapping employment, gaps over 90 days, missing per-employer documents |
| Education | declared qualifications, degree certificate, marksheet, **resume** | institution / university, degree, specialisation, graduation year |
| Documents | case requirements | missing required document, unreadable or low-quality document, a file that reads like a different document type |

A resume takes part only where it clearly states a value, and only for the employer or
qualification it names; it never makes a case *incomplete*. Every finding cites its evidence
(declared value and/or document field) and has impact `REVIEW_REQUIRED` or `INCOMPLETE`. The
case's preliminary outcome stays one of `NO_MISMATCH_DETECTED`, `REVIEW_REQUIRED`, `INCOMPLETE`.

Example (from the specification): candidate declared Jan 2021, the experience letter (or resume)
shows Mar 2021 → *Employment start date differs*, `REVIEW_REQUIRED`: "Candidate declared
“2021-01-…”; Experience letter shows “Mar 2021”." Explanations always end with "Human review is
required." and pass the product language policy (no "fake", "fraud", "genuine", "verified").

## 10. Evidence matrix

Each comparison run keeps a snapshot of the evidence matrix. On the case's *Evidence* tab and on
the preliminary review page, choose how to read it:

* **Table by source** – one row per field, one column per source (candidate declared, each
  document), with a per-cell marker (Same / Possible match / Differs / Not available), the
  extraction confidence of each document value, and the row's result with its reason.
* **List of checks** – the specification's layout, one line per field and document:

  | Check | Candidate value | Document value | Source | Confidence | Status | Reason |
  |---|---|---|---|---|---|---|
  | Degree | B.Tech | Bachelor of Technology | Degree certificate | High (95%) | Match after normalising | Same as the candidate's declared value after normalising: degree abbreviation. |
  | Graduation year | 2021 | 2020 | Degree certificate | High (95%) | Discrepancy | Candidate declared “2021”; Degree certificate shows “2020”. |
  | Employment start | 2021-01-04 | Mar 2021 | Experience letter | High (95%) | Discrepancy | Candidate declared “2021-01-04”; Experience letter shows “Mar 2021”. |

  *Confidence* is the extraction confidence of the reviewed value: High ≥ 85 %, Medium 60–84 %,
  Low < 60 % (low values approved without correction get a "check against the original"
  finding); *Corrected by analyst* when a person edited it. *Status* is per check – Match,
  Match after normalising, Discrepancy, Not found in document – and never a verdict on the
  candidate or the document. The case's preliminary outcome is still one of
  `NO_MISMATCH_DETECTED`, `REVIEW_REQUIRED`, `INCOMPLETE`.

Runs made before this version have no confidence or reason in their snapshot; those cells show
"—". Re-importing the employee later updates the candidate's allowed fields only; it
never changes the case.

## 11. BGV analyst review (assigned analyst or Administrator)

On **Human Review** (case workspace → Discrepancies, or the preliminary review page) each
AI-assisted finding shows: the finding and its reason, the evidence with the extracted values,
the extraction confidence of each document value, and the discrepancy type and rule. The
analyst then takes one of these actions. Each one is kept as history and written to the audit
trail.

| Action | What it does | Effect on the case |
|---|---|---|
| **Accept finding** | The difference stands. Reason: *Requires authoritative verification* or *Insufficient evidence*. | Stays a follow-up: `REVIEW_REQUIRED` / `INCOMPLETE`. |
| **Reject finding** | The analyst checked and cleared it. Reason: *No material difference*, *Acceptable explanation*, *Additional evidence received*, *Candidate data corrected* or *AI extraction corrected*. | No longer counts against the outcome. |
| **Request more information** | Sends the candidate a neutral question and a new single-use link to reply and add documents. | None until a decision is made. |
| **Add comment** | Internal note for the review team. It is never shown to the candidate. | None. |
| **Escalate** | Refers the finding to an Administrator. | Counts as open: the report cannot be approved, and only an Administrator can accept or reject it. Their decision ends the escalation. |

Rules:

* Every decision, comment and escalation needs a note of at least 10 characters. The note must
  use neutral wording; the product language policy rejects words such as "fake" or "fraud".
* A decision can be changed later. The new decision becomes the current version and the
  earlier ones stay in the history.
* The audit trail records who did what, when, the code, and accept or reject. Note text is
  never written to the audit trail.
* Comments and escalations are append-only: the database refuses updates and deletes.
* The result is always an *AI-Assisted Preliminary BGV Result*. It is never an official
  verification.

## 12. BGV status sync to Zoho People (HR and Administrator)

VerifyAI can write each case's preliminary BGV status to the employee's record in Zoho People.
It uses Zoho's documented *Update Records* API (`POST {people}/api/forms/json/employee/updateRecord`).

**Set up (once):**

1. In Zoho People, add a field for each value below to the **Employee** form, for example single-line
   text fields named `BGV_Case_ID`, `BGV_Status`, `BGV_Review_Status`, `BGV_Completed_Date` and,
   optionally, `BGV_Result_Type`. VerifyAI never assumes Zoho field names.
2. On the server, grant update access and connect again:
   `ZOHO_SCOPES=ZOHOPEOPLE.forms.READ,ZOHOPEOPLE.forms.UPDATE`. Until the connection has
   `ZOHOPEOPLE.forms.UPDATE`, nothing is sent and the page says why.
3. **Integrations → Zoho People → BGV status sync → Choose status fields**: enter the Zoho field
   label for each value and the date format. Each value needs its own field. Changes are
   versioned and audited.

**What is sent, and nothing else:**

| Value | Example |
|---|---|
| BGV case ID | `BGV-2026-00001` |
| BGV status | one of the six statuses below |
| Review status | `NOT_STARTED`, `IN_REVIEW`, `AWAITING_CANDIDATE`, `ESCALATED` or `COMPLETED` |
| Completed date | The date an analyst approved the preliminary report, in the chosen format; empty until then |
| Result type (optional) | Always `AI-Assisted Preliminary BGV Result` |

Documents, OCR text, extracted values, AI reasoning, discrepancy details and evidence are never
sent.

**BGV statuses.** VerifyAI keeps its three preliminary outcomes. These six labels are only for Zoho:

| BGV status | When |
|---|---|
| `PENDING` | Waiting for the candidate (draft, invited, consent, information or documents pending) |
| `IN_PROGRESS` | Documents are being read and the extracted values checked |
| `REVIEW_REQUIRED` | A BGV analyst is reviewing the findings (preliminary review, clarification, analyst review) |
| `CLEAR_PRELIMINARY` | Report approved with the outcome *No mismatch detected* |
| `DISCREPANCY_FOUND` | Report approved with the outcome *Review required*: an analyst confirmed a difference that needs authoritative verification |
| `INSUFFICIENT_INFORMATION` | Report approved with the outcome *Incomplete* |

**Sending:**

* **One case (HR or Administrator):** case workspace → Candidate Details → *Zoho People status*
  shows exactly what will be sent. *Send status to Zoho* sends it; *Send again* resends unchanged
  values.
* **All changed cases (Administrator):** *Sync changed cases* sends every Zoho-linked case whose
  values changed since they were last sent, up to 50 per run (the result says how many remain).
  A run stops early if Zoho refuses in a way every later call would share, for example its rate
  limit (300 calls a minute).

Rules:

* Only cases whose candidate was imported from Zoho are sent, and only the candidate's newest case
  that is not cancelled, so an older case never overwrites a newer one.
* Sending is idempotent: values that have not changed since the last successful send are not sent
  again unless someone chooses *Send again*.
* The Zoho record is the one the employee was imported from. If its ID is unknown, VerifyAI looks
  it up once by the Zoho employee ID.
* Every attempt, sent or not, is kept (append-only: the database refuses updates and deletes) and
  audited with the case, the statuses and the field names. Failures show Zoho's error code.
* Status sync is not automatic yet: nothing is sent until someone selects send or sync.

## 13. Employee webhook from Zoho People (Administrator sets up; runs automatically)

When an employee is added or changed in Zoho People, a Zoho workflow can call VerifyAI, which
then creates or updates the candidate. The steps are: receive → validate → duplicate check →
find the employee → create or update the candidate → audit.

**Endpoint:** `POST /api/v1/integrations/zoho/webhook`, also reachable at the specification's
path `POST /api/integrations/zoho/webhook`. Zoho must reach it over the internet (HTTPS); a local
address such as `127.0.0.1` does not work.

**Set up:**

1. **Integrations → Zoho People → Employee webhook → Create secret.** Copy the secret; it is
   shown only once. VerifyAI stores only its SHA-256 digest. *Replace secret* rotates it and
   *Turn off webhook* revokes it; both take effect immediately.
2. In Zoho People: **Settings → Automation → Webhooks → Add Webhook** for the Employee form,
   method POST, URL as above. Add a custom header `X-VerifyAI-Webhook-Token` with the secret.
   Never put the secret in the URL; VerifyAI refuses it there.
3. Add the parameters below and attach the webhook to a workflow on employee create or edit.

| Parameter | Required | Value |
|---|---|---|
| `employee_id` | Yes | The employee's Zoho employee ID (the Employee ID placeholder) |
| `event` | No | A label, e.g. `employee.updated` |
| `event_id` | No | A value unique to each change, e.g. the record's modified time; with it, each change is handled exactly once |

Bodies may be form-encoded or JSON, up to 16 KB.

**What happens:**

* **Validate:** the secret must match an active secret, and the organisation must be active.
  Requests are also limited per source IP (120 a minute by default). Refused requests are not
  stored.
* **Duplicate check:** with an `event_id`, an event is handled at most once. Without one, an
  identical request within 10 minutes is ignored as a duplicate. A database lock per event
  stops two copies racing each other. Failed attempts are not duplicates, so Zoho's *redo*
  works.
* **Find employee:** only `employee_id` is used. VerifyAI reads the employee again from the
  Zoho People API with the saved field mapping. Any other data in the request is ignored.
* **Create or update:** the same rules as *Import from Zoho* (section 5). A linked employee's
  allowed fields are updated; a new employee becomes a candidate; a candidate with the same
  email is **not** linked automatically, and the call is marked *Needs HR*. Nothing creates a
  duplicate candidate.
* **Audit:** every authenticated call is kept, append-only, with the result, the event label
  and the Zoho employee ID; the request body is never stored. It is audited as a system action
  and appears as *Zoho event* in the sync history. Bodies, secrets and tokens are never logged.

**Answers to Zoho:** `200` when the call was handled, including duplicates, unknown employees
and *Needs HR*. An error status means VerifyAI could not process it: `422` missing
`employee_id`, `409` field mapping not saved, `503` Zoho not connected or not reachable. These
appear in Zoho's failed webhooks, where an administrator can redo them. Refusals: `401` bad
secret, `413` too large, `415` unsupported format, `429` too many requests.

## 14. Security, audit and testing summary (Milestone 12)

**What crosses the boundary**

| Direction | What | What never crosses |
|---|---|---|
| VerifyAI → Zoho | OAuth calls; employee searches by Zoho employee ID; status updates (case ID, BGV status, review status, completed date, optional result type) | Documents, OCR text, extracted values, AI reasoning, discrepancy details, evidence, candidate portal data |
| Zoho → VerifyAI | Employee records read through the API; webhook calls carrying an employee ID | Anything in a webhook other than `employee_id`, `event` and `event_id` is ignored |

**Where secrets live**

| Secret | Stored | Never in |
|---|---|---|
| Zoho client secret | Server environment only | Database, logs, audit, API responses |
| Zoho refresh token | AES-GCM ciphertext bound to the organisation (or only in the environment) | Logs, audit, API responses |
| Zoho access token | Process memory, at most 1 hour | Database, logs, audit, API responses |
| Webhook secret | SHA-256 digest; shown once on creation | URLs, logs, audit, later API responses |

**Controls**

* Every Zoho endpoint is denied by default and checked by role. HR and Admin import and send a
  case's status; only Admin connects, maps fields, runs bulk syncs and manages the webhook
  secret; Auditors read. The only public endpoint is the webhook, which needs the secret header
  and is limited in rate and size. CSRF protection applies to every signed-in change.
* Every Zoho endpoint commits its database changes *before* answering, so neither a user nor
  Zoho is told "done" for a change that was not saved.
* Logs and audit details mask Zoho OAuth tokens, `Zoho-oauthtoken`/`Bearer` header values and
  webhook secrets, in addition to the existing identifier, phone and email masking. The
  integration code itself logs only error class names.
* Zoho values have control characters (such as NUL) removed before use, so a malformed Zoho
  record cannot break an import.
* Tenant isolation (row-level security) covers every integration table. Imports, pushes and
  webhook events are append-only. The audit log is hash-chained, and "Verify integrity" checks
  it.

**Automated tests** (fake Zoho, synthetic data; no live Zoho account or real candidate data)

* An end-to-end journey: connect, test, map fields, webhook import, HR import (no duplicate),
  case, status sync, webhook update and bulk sync. Afterwards a sweep confirms that no token,
  client secret, webhook secret, candidate email, phone or name appears in the logs, audit
  details, integration tables or integration API responses, every action was audited, and the
  audit chain verifies.
* A role × endpoint permission matrix covering every Zoho endpoint. A test fails if a new
  endpoint is added without an entry. Also covered: no session, no CSRF token, and other
  organisations.
* A check that every Zoho route commits before answering on one shared session.
* Per-milestone suites: `test_zoho_connection`, `test_zoho_employee_preview`,
  `test_zoho_employee_import`, `test_zoho_bgv_case`, `test_zoho_document_processing`,
  `test_zoho_status_sync`, `test_zoho_webhooks`, `test_zoho_security`, and unit tests for
  masking and status values.

**Known limits:** rate limits are counted per server process; webhook calls cannot be signed by
Zoho (the secret header is the documented option); and nothing has been tested against a real
Zoho account yet.

## Security

* OAuth 2.0 authorization-code flow with `access_type=offline`; one-time `state` stored only as
  a SHA-256 hash, bound to the administrator, valid 10 minutes.
* The sign-in server returned by Zoho is accepted only if it is a known Zoho accounts domain.
* The refresh token is stored AES-GCM-encrypted (bound to the organisation); access tokens live
  only in memory and are refreshed before they expire (Zoho access tokens last 1 hour).
* Secrets are sent only in POST bodies or the `Authorization` header – never in URLs – and are
  never written to logs, the audit trail or API responses.
* Disconnect deletes the stored token and asks Zoho to revoke it (best effort; Zoho's revoke
  endpoint could not be confirmed in its public documentation).
* Only Administrators manage the connection; Auditors can view it and the sync history.
* Status sync: HR and Administrators send one case (permission `integrations:sync`); only
  Administrators choose the status fields and run a sync of all changed cases.
* Webhook: the only public Zoho endpoint. It needs the per-organisation secret header and is
  limited in rate and size. Only Administrators create, replace or revoke the secret; Auditors
  can see the recent calls.
