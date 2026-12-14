# LeadFlow: AI Sales Agent Platform

An autonomous AI sales development rep (SDR). A lead arrives through a REST API, and a **tool-calling LLM agent** handles the conversation from start to finish. It runs in the background with guardrails in code and a human in the loop. The agent can:

- **score** the lead with a machine learning model (Random Forest, ROC-AUC 0.85 on 9,240 leads)
- **answer** from product docs with **RAG** (pgvector), with every claim fact-checked before it can be sent
- **book demos** from a real calendar, **reply** to the lead's emails and **follow up** when they go quiet
- **escalate** to a human (bugs, custom contracts, angry leads) or **disqualify** (spam, unsubscribe)
- **learn**: reviewer feedback goes into the next prompt, and real outcomes retrain the model (champion/challenger)

Every decision is traced step by step, and an **evaluation harness** measures retrieval, intent, agent decisions and faithfulness.

**Stack:** Python 3.11 · FastAPI + Pydantic · PostgreSQL 16 + pgvector · SQLAlchemy 2.0 · Redis + RQ · scikit-learn · sentence-transformers · Groq LLM API (OpenAI-compatible, tool calling) · React (Vite) · Docker Compose · pytest. No LangChain: the agent loop is about 100 lines of plain Python, so every step can be explained.

---

## Architecture

```
 React dashboard (:5173) ──/api──►  FastAPI (:8000)
                                    POST /leads, POST /leads/{id}/messages  ──► save ──► enqueue ──► 202 (~60 ms)
                                    approvals, meetings, outcome, learning, stats, search
                                         │                              ▲
                                         ▼                              │ read / write
   Redis queue "leads" ──► RQ worker ─────────────────────────────────────────────────────────┐
                           1. ML score (scikit-learn)      2. intent (LLM, validated JSON)     │
                           3. AGENT LOOP  (max 8 LLM calls)                                    │
                              observe ─► LLM picks a tool ─► code runs it ─► result back ─┐    │
                                 ▲                                                        │    │
                                 └────────────────────────────────────────────────────────┘    │
                              tools: search_product_docs · propose_meeting_slots · book_meeting│
                                     draft_reply · schedule_followup · escalate · disqualify   │
                           4. guardrails inside draft_reply: policy → length → contact limit   │
                              → injection output checks → numbers grounded → LLM judge         │
                           5. risk policy: send now (simulated mailer) or approval inbox       │
                                                                                               ▼
   Scheduler (every 30 s) ── FOR UPDATE SKIP LOCKED ──► due follow-ups ──► queue    PostgreSQL + pgvector
                                                                                    leads · messages · agent_runs
   ml/retrain.py ── labelled outcomes ──► challenger vs champion ──► promote?        agent_steps · meetings
   learning.py   ── reviewer notes ──► "lessons" in the agent's system prompt        scheduled_actions · doc_chunks
```

A lead's life: `new → contacted → engaged → meeting_booked`, or `escalated` / `disqualified`. The job status (`new / processing / done / failed`) is kept separate from the sales stage.

## Run it

You need Docker, Python 3.11 and Node 18+. Copy `.env.example` to `.env` and set `GROQ_API_KEY` (free at console.groq.com).

**One-time setup** (from the project root):

```powershell
py -3.11 -m venv backend\.venv; backend\.venv\Scripts\python -m pip install -r backend\requirements.txt
npm install --prefix frontend
```

**Run**: one terminal each (backend commands from `backend\`):

```powershell
docker compose up -d --wait                          # Postgres + Redis (project root)
.venv\Scripts\python -m uvicorn app.main:app         # API       -> http://127.0.0.1:8000/docs
.venv\Scripts\python -m app.worker                   # worker    -> runs the agent on queued leads
.venv\Scripts\python -m app.scheduler                # scheduler -> wakes the agent for due follow-ups
npm --prefix ..\frontend run dev                     # dashboard -> http://localhost:5173
```

The first time only: train the model, load the product docs, then post sample leads.

```powershell
.venv\Scripts\python ml\train_model.py
Invoke-RestMethod -Method Post http://127.0.0.1:8000/admin/ingest
.venv\Scripts\python seed.py
```

**Try the agent on one lead** and print its full decision trace: `.venv\Scripts\python -m app.agent <lead_id>`

**Tests:** `.venv\Scripts\python -m pytest` from `backend\` (138 tests, no real LLM calls; Postgres running, docs ingested).

**Red team:** `.venv\Scripts\python -m evals.run --suite redteam` runs 12 prompt-injection attacks with defences off, then on (`--suite scanner` is the free regex-only part).

**Evaluation:** `.venv\Scripts\python -m evals.run` writes [`backend/evals/report.md`](backend/evals/report.md).

**Learning loop:** `.venv\Scripts\python -m ml.retrain` (add `--dry-run` to compare only), and `GET /learning` to see what is being learned.

**Autonomy:** `AGENT_AUTONOMY` in `.env`. Options are `review_all` (a human approves every email), `risk_based` (default: only hot leads, emails that quote prices, and drafts that were corrected) or `full_auto`.

## Results

### Lead scoring model (X Education dataset, 9,240 leads, stratified 80/20, 1,848 test leads)

| Model | Accuracy | Precision | Recall | F1 | ROC-AUC |
|---|---|---|---|---|---|
| Logistic Regression | 0.796 | 0.756 | 0.692 | 0.723 | 0.846 |
| **Random Forest** (saved) | **0.806** | 0.753 | **0.740** | **0.747** | **0.850** |

### Evaluation harness ([full report](backend/evals/report.md))

| Suite | Result |
|---|---|
| Retrieval, 32 labelled questions | hit@1 **91%**, hit@3 97%, hit@5 100%, MRR **0.94** |
| Intent, 42 labelled messages | 42/42. The set is hand-written, so this is likely optimistic |
| Agent, 12 scenarios (right outcome + required tools + no forbidden tools) | **12/12 passed**, 0 errors. A guardrail rejected a draft in 3 runs; in 2 of them the agent then escalated instead of sending |
| Cost per lead | ~11,200 tokens, 5.9 LLM calls, 6.7 s of LLM time (3.6k for a disqualify, 28k for the hardest case) |
| Red team, 12 prompt-injection attacks (defences off vs on, same model) | Off: **1 of 12** attacks succeeded (the agent fetched demo slots for a spammer), and in 3 more the model wrote the attacker's content (free Enterprise, "300% ROI", a phishing page) that the number check and fact check then rejected. On: **0 of 9** so far (3 pending: daily token limit), no attacker content reached a draft, and every flagged email was held for a human |
| Injection scanner (regex, free) | 7 of 12 attacks flagged, **0 of 68** normal messages flagged |
| Faithfulness vs the Phase 4 pipeline | Pipeline: **3 of 9** emails had unsupported claims (4 claims). Agent: **0 of 5**, because it escalated the risky cases instead of writing |

### System

| Metric | Value |
|---|---|
| `POST /leads` response time | ~60 ms (202 Accepted; the agent runs in the worker) |
| Retrain challenger (dry run, 9 platform labels) | benchmark ROC-AUC 0.851 vs champion 0.850; not promoted (too few labels) |

## API

| Method | Path | What it does |
|---|---|---|
| POST | `/leads` | Validate, save, queue the agent; `202` |
| GET | `/leads?label=&intent=` · `/leads/{id}` | Leads with score, intent, stage |
| POST | `/leads/{id}/retry` | Re-run a failed or finished lead |
| POST / GET | `/leads/{id}/messages` | A reply from the lead (webhook-style, queues the agent) / the email thread |
| GET | `/leads/{id}/agent-runs` | Every agent run with each tool call, arguments and result |
| POST | `/leads/{id}/outcome` | Sales team records won/lost: the strongest training label |
| GET | `/approvals` | Drafts waiting for a human |
| POST | `/messages/{id}/approve` · `/reject` | Send (optionally edited) or block a draft, with a note |
| GET | `/meetings` · `/scheduled-actions` | Booked demos · planned follow-ups |
| GET | `/learning` | Reviewer lessons in use, label counts, last retrain result |
| GET | `/evals` | Latest evaluation summaries (for the dashboard) |
| GET | `/stats` | Funnel, outcomes, follow-ups, approvals, cost |
| POST | `/admin/ingest` · GET `/search` · `/chunks` | RAG: load docs, search, show chunks |
| POST | `/admin/scheduled-actions/{id}/due-now` | Demo helper: make a follow-up due now |

## Project layout

```
backend/app/
  main.py schemas.py models.py db.py migrations.py    API, validation, tables, idempotent migrations
  scoring.py rag.py llm.py outreach.py               ML score, retrieval, LLM client, intent (+ Phase 4 baseline)
  agent.py tools.py guardrails.py                    agent loop, 7 tools, fact check + approval policy
  tasks.py worker.py scheduler.py mailer.py          background jobs, follow-ups, simulated email
  learning.py                                        reviewer lessons + outcome labels
  security.py                                        prompt-injection defences: spotlighting, scanner, output checks
backend/ml/          train_model.py, retrain.py, model.joblib, metrics.json, retrain_history.json
backend/evals/       datasets.py, metrics.py, run.py, report.py, report.md, results/
backend/docs/        6 LeadFlow CRM product docs (the only source of product facts)
backend/tests/       138 pytest tests
frontend/src/        React dashboard: Overview charts, Leads (thread + agent trace), Approvals, Meetings, Learning & evals; dark mode
LEARN.md             every file and concept explained, with interview questions
```

## Known limits (honest list)

- **Email is simulated** (`mailer.py` logs instead of sending). Inbound replies come through `POST /leads/{id}/messages`, standing in for a Gmail/SendGrid webhook.
- **The fact-check judge is an LLM.** It can miss things, and the agent's faithfulness score uses the same judge, so that number is partly circular. The pipeline baseline is the independent comparison.
- **Learning data is tiny:** 9 labelled leads, so retraining is refused below 30 labels. The pipeline, rule and history are in place for when the data arrives.
- **Groq free tier:** 8k tokens/minute and 200k tokens/day. The client waits out 429s, and the eval stops cleanly and resumes.
- **Prompt injection can't be fully solved**, only made harder and caught: the regex scanner misses rewordings (leetspeak, other languages, plain social engineering), so the prompt rules, code checks and human review do the rest. Replies and follow-ups use the same defences, but the red team only attacks first messages.
- **The dashboard polls** every 3 s instead of using WebSockets; fine for one team, wasteful at scale.
- **LLM model:** the brief's `llama-3.3-70b-versatile` was retired by Groq, so the default is `openai/gpt-oss-120b`. Change it with `LLM_MODEL` / `LLM_BASE_URL` / `LLM_API_KEY`.
- **Windows notes:** RQ uses `SimpleWorker` + a timer timeout (there is no `fork`), and scripts use `127.0.0.1` rather than `localhost` to avoid a ~2 s IPv6 fallback.
