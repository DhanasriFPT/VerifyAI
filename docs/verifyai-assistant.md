# VerifyAI Assistant

"Ask VerifyAI" is a chat for staff and candidates. It answers questions about background check cases and quotes approved guides. It never decides anything and never changes a case.

## How an answer is made

1. The server checks who is asking, who owns the conversation, and whether they may ask about the case.
2. Rules decide what kind of question it is. No AI is used for this step.
3. The server loads only the data needed for that question.
4. If an AI model is switched on, it may add short explanations. The server checks every sentence.
5. The answer is checked, saved, recorded in the audit trail, and shown with its sources.

Facts, values and suggestions always come from the database and fixed rules, never from the AI.

| Part | Where |
| --- | --- |
| Chat backend | `backend/src/verifyai/modules/chat/` |
| Guides and search | `backend/src/verifyai/modules/knowledge/` |
| Optional local AI model | `backend/src/verifyai/ai/ollama.py` |
| Chat screen | `frontend/src/features/chat/` |
| Guides and status page | `frontend/src/features/knowledge/` |

Inside the chat backend: `policy.py` (access), `intents.py` (question rules), `facts.py` and `evidence.py` (data), `explaining.py` and `prompts.py` (AI), `validation.py` and `safety.py` (checks), `service.py` (the order of steps).

## Who can do what

| Role | Can ask about | Cannot get |
| --- | --- | --- |
| Candidate | Own status, missing documents, next step, requested corrections, candidate guides | Other people's cases, internal notes, findings or outcomes |
| HR | Status, documents, next step and the approved report of cases they can open | Draft reports, raw evidence, audit trail |
| BGV Analyst | Differences, evidence, comparison and review steps of cases assigned to them | Other analysts' cases, audit trail |
| Auditor | Audit history, evidence, reports and stored explanations (read only) | Any change |
| Admin | Case lists, status, missing documents, outcome and next step of every case in the organization; guides, health and usage numbers | Document contents, differences, reports, audit trail |

Permissions: `chat:access` (all staff), `chat:manage` and `knowledge:manage` (Admin). Candidates use their own session, which covers one case.

A person with Admin and another role gets the case access of the other role. The older **AI Assistant** page is separate and unchanged: administrators can still use it for any case.

## Set it up

```powershell
cd backend
.venv\Scripts\python.exe -m alembic upgrade head   # adds the chat and guide tables
```

Restart the backend. Then, as Admin, open **Assistant Guides**, choose **Add starter guides**, read each one and approve the ones that fit.

### Settings

All names start with `VERIFYAI_`.

| Name | Default | Meaning |
| --- | --- | --- |
| `CHAT_ENABLED` | `true` | Switch the chat on or off |
| `CHAT_MAX_MESSAGES` | `30` | Questions (and new conversations) per person in one window |
| `CHAT_WINDOW_SECONDS` | `300` | Length of the window |
| `CHAT_IP_MAX_REQUESTS` | `300` | Requests per internet address in one window, per server process |
| `CHAT_MESSAGE_MAX_CHARS` | `1000` | Longest question (at most 4000) |
| `CHAT_KNOWLEDGE_THRESHOLD` | `0.6` | Share of a question's words that a guide section must contain |
| `CHAT_KNOWLEDGE_MAX_PARTS` | `3` | Guide sections quoted in one answer |
| `CHAT_AI_PROVIDER` | `rules` | `rules` (no AI) or `ollama` |
| `CHAT_OLLAMA_URL` | `http://127.0.0.1:11434` | Address of Ollama |
| `CHAT_OLLAMA_MODEL` | empty | Name of an installed model; required with `ollama` |
| `CHAT_OLLAMA_ALLOW_REMOTE` | `false` | Allow an Ollama server on another machine that you run yourself |
| `CHAT_AI_TIMEOUT_SECONDS` | `60` | Longest wait for the model |
| `CHAT_AI_MAX_OUTPUT_TOKENS` | `800` | Longest model answer |
| `CHAT_AI_MAX_CONCURRENT` | `1` | Model calls at the same time, per server process |

### Optional: a free local AI model

1. Install Ollama and download a model that fits your computer.
2. Set `VERIFYAI_CHAT_AI_PROVIDER=ollama` and `VERIFYAI_CHAT_OLLAMA_MODEL` to the model's name.
3. Restart the backend. **Assistant Guides** shows whether the model works.

Case data stays on this computer unless remote use is allowed. This setting does not change how documents are read. Try the model with made-up cases first: no real model has been tested with this feature yet.

### pgvector

Not used. Guides are found with PostgreSQL text search, which needs nothing installed. Another search can be added behind `KnowledgeRetriever` in `modules/knowledge/retrieval.py`. It must check organization, approval and role before it compares text.

## Guides

- Text starts each topic with a line like `## How to upload a document`.
- A new or changed guide is a **draft**. The assistant uses only **approved** guides.
- Approving a new version retires the old one. Text is never changed in place.
- Wording that VerifyAI does not allow (for example, judging a person) is refused.
- Starter guides are the Markdown files in `modules/knowledge/starter/`.

## Security

- **Access** is checked on the server for every request, and again after an AI answer.
- **Cases that do not exist and cases you may not see** give the same answer.
- **Tenant separation:** row-level security applies to all chat and guide tables.
- **Commands hidden in documents, candidate data or questions** are treated as text.
- **AI sentences are removed** if they cite an unknown source, contain a number or name that is not in the evidence, judge a person, or contain links or code.
- **Decisions are refused:** clearing, rejecting, hiring, closing, editing or contacting anyone.
- **Nothing is shown as HTML.**
- **Failures:** if the AI fails, recorded data is still shown. Database errors give a plain message.

## Privacy

- Identity, phone, bank and card numbers, email addresses, passwords and OTPs are masked before a message is saved. Unusual spellings can slip through.
- Evidence is used only while the candidate's consent is active. After withdrawal, old evidence answers are hidden. They are not deleted, and they return if consent is given again.
- The audit trail records who, role, kind of question, case, sources, model and prompt version. It never records the text.
- Conversations are archived, not deleted. There is no automatic deletion yet.
- Database error messages no longer contain values. This applies to the whole application.

## API

All under `/api/v1`. Candidates use the same conversation, message, feedback and suggestion paths under `/candidate/chat`.

| Method | Path | What it does |
| --- | --- | --- |
| GET | `/chat/suggestions?case_id=` | Suggested questions and the case, if allowed |
| GET, POST | `/chat/conversations` | List or start conversations |
| GET | `/chat/conversations/{id}` | One conversation with its messages |
| PATCH | `/chat/conversations/{id}` | Archive it: `{"status": "ARCHIVED"}` |
| POST | `/chat/conversations/{id}/messages` | Ask: `{"content": "..."}` |
| POST | `/chat/messages/{id}/feedback` | Rate an answer once: `UP` or `DOWN` |
| GET | `/chat/health`, `/chat/metrics` | Status and usage numbers (Admin) |
| GET, POST | `/knowledge` | List guides or add a draft (Admin) |
| POST | `/knowledge/starter` | Add the starter guides as drafts (Admin) |
| POST | `/knowledge/{id}/approve`, `/retire` | Approve or retire a guide (Admin) |

Changes need the CSRF header. Errors use the usual problem format with a request ID.

## Tests

```powershell
cd backend
.venv\Scripts\python.exe -m pytest tests/unit/test_chat_rules.py tests/unit/test_chat_explaining.py
.venv\Scripts\python.exe -m pytest tests/integration/test_chat.py tests/integration/test_chat_explanations.py tests/integration/test_chat_security.py tests/integration/test_knowledge.py
cd ..\frontend
npx vitest run src/features/chat src/features/knowledge
cd ..\e2e
npx playwright test chat.spec.ts
```

All test data is made up. No real AI model is called.

## Problems and fixes

| Problem | What to do |
| --- | --- |
| The chat shows an error right away | Run `alembic upgrade head` and restart the backend |
| "Approved guides do not have enough information" | Approve a guide for that role, or use words from the guide |
| "I can only help with..." | Ask in other words, or use a suggested question |
| No case is shown | Analysts need to be assigned to the case |
| "Too many questions" | Wait, or raise `CHAT_MAX_MESSAGES` |
| AI explanation is unavailable | Check that Ollama runs and the model name is right; answers still work |
| The answer says it is hidden | The candidate's consent is not active |
| `seed-demo-scenarios` stops with error 409 | Set `VERIFYAI_AUTO_DRAFT_REPORT=false` while running it |

## Known limits

- English only, and questions are matched by words.
- No streaming. **Stop** ends the wait in the browser; the server may still save the answer.
- No embeddings or vector search.
- One administrator can add and approve the same guide.
- The limit per internet address is counted per server process.

## Ideas for later

Automatic deletion after a set time, more languages, approval by a second person, search by meaning, and actions that a person must confirm.
