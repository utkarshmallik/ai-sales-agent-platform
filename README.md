# LeadFlow: AI-Powered Sales Development Platform

Sales teams get hundreds of leads and waste time on the wrong ones. This platform takes in a lead through a REST API and, in the background:

1. **Scores** it with a machine learning model: how likely is it to convert? (0–100, hot / warm / cold)
2. **Classifies intent** with an LLM: pricing, demo request, support, not interested, spam
3. **Drafts a personalised reply** with **RAG**: it retrieves real facts from product documents, and a check rejects any number that isn't in those documents
4. Shows everything on a **React dashboard** that updates every 3 seconds

**Stack:** Python 3.11 · FastAPI + Pydantic · PostgreSQL 16 + pgvector · SQLAlchemy 2.0 · Redis + RQ · scikit-learn · sentence-transformers · Groq LLM API · React (Vite) · Docker Compose · pytest

---

## Architecture

```
                         ┌──────────────────────────────┐
   Browser               │  React dashboard (Vite :5173)│
   (polls every 3 s) ───►│  /api/* proxied to FastAPI   │
                         └──────────────┬───────────────┘
                                        │ HTTP (JSON)
                                        ▼
┌───────────────────────────────────────────────────────────────────┐
│ FastAPI (:8000)                                                   │
│  POST /leads ──► validate (Pydantic) ──► INSERT lead (status=new) │
│              ──► enqueue job ──► reply 202 Accepted   (~60 ms)    │
│  GET /leads, /leads/{id}, /stats, /search, /chunks                │
└───────┬──────────────────────────────────────────┬────────────────┘
        │ push job: process_lead(id)               │ read / write
        ▼                                          ▼
┌───────────────┐   pop job    ┌─────────────────────────────────────┐
│ Redis (:6379) │─────────────►│ RQ worker (python -m app.worker)    │
│ queue "leads" │              │  1. ML score    (scikit-learn, ms)  │
└───────────────┘              │  2. intent      (LLM, JSON)         │
                               │  3. retrieve    (pgvector top-3)    │
                               │  4. draft       (LLM + CONTEXT)     │
                               │  5. number check, regenerate once   │
                               │  6. save result, status=done (~2 s) │
                               └────────┬───────────────────┬────────┘
                                        │                   │ HTTPS
                                        ▼                   ▼
                         ┌───────────────────────────┐  ┌──────────────┐
                         │ PostgreSQL 16 + pgvector  │  │ Groq LLM API │
                         │ leads · lead_results ·    │  │ (any OpenAI- │
                         │ doc_chunks (vector(384))  │  │  compatible) │
                         └───────────────────────────┘  └──────────────┘
```

## Run it

You need Docker, Python 3.11 and Node 18+. Copy `.env.example` to `.env` and set `GROQ_API_KEY` (free at console.groq.com).

**One-time setup** (from the project root):

```powershell
py -3.11 -m venv backend\.venv; backend\.venv\Scripts\python -m pip install -r backend\requirements.txt
npm install --prefix frontend
```

**Run in 5 commands**, each in its own terminal (run the backend ones from `backend\`):

```powershell
docker compose up -d --wait                          # 1. Postgres + Redis (project root)
.venv\Scripts\python -m uvicorn app.main:app         # 2. API      -> http://127.0.0.1:8000/docs
.venv\Scripts\python -m app.worker                   # 3. worker   -> processes queued leads
npm --prefix ..\frontend run dev                     # 4. dashboard -> http://localhost:5173
.venv\Scripts\python seed.py                         # 5. post 30 sample leads
```

The first time only, before seeding: train the model and load the product docs.

```powershell
.venv\Scripts\python ml\train_model.py
Invoke-RestMethod -Method Post http://127.0.0.1:8000/admin/ingest
```

**Tests** (Postgres must be running, docs ingested): `.venv\Scripts\python -m pytest` from `backend\` (28 tests).

## Results

### Lead scoring model (X Education dataset, 9,240 leads, stratified 80/20 split, 1,848 test leads)

| Model | Accuracy | Precision | Recall | F1 | ROC-AUC |
|---|---|---|---|---|---|
| Logistic Regression | 0.796 | 0.756 | 0.692 | 0.723 | 0.846 |
| **Random Forest** (saved) | **0.806** | 0.753 | **0.740** | **0.747** | **0.850** |

Features: Lead Source, Last Activity, TotalVisits, Total Time Spent on Website, Page Views Per Visit. The most important is time on site (0.46 importance). Chosen by ROC-AUC because the product ranks leads by score.

### System

| Metric | Value |
|---|---|
| `POST /leads` response time | ~60 ms (202 Accepted) |
| Background processing per lead | ~1.9 s (LLM ≈ 1.7 s of it) |
| Drafts passing the number-grounding check | 100% (20 of 20; 19 on the first try, 1 after regeneration) |
| Retrieval: "how much is the pro plan" | Pro pricing chunk ranked 1st (cosine distance 0.26) |

## API

| Method | Path | What it does |
|---|---|---|
| POST | `/leads` | Validate, save, queue processing; returns `202` with the id |
| GET | `/leads?label=&intent=` | Leads with results, highest score first |
| GET | `/leads/{id}` | One lead + result |
| POST | `/leads/{id}/retry` | Re-queue a failed lead |
| GET | `/stats` | Counts by status / label / intent, avg LLM latency, grounded rate |
| POST | `/admin/ingest` | Chunk + embed `backend/docs/*.md` into pgvector |
| GET | `/search?q=&k=` | Top-k doc chunks by cosine distance |
| GET | `/chunks?ids=` | Chunk texts (shows which facts a draft used) |

Interactive docs: http://127.0.0.1:8000/docs

## Screenshots

> _Placeholder: dashboard with stats cards and leads table_ → `docs/screenshots/dashboard.png`

> _Placeholder: lead detail with drafted message, grounding badge and RAG chunks_ → `docs/screenshots/lead-detail.png`

> _Placeholder: FastAPI /docs page_ → `docs/screenshots/api-docs.png`

## Project layout

```
docker-compose.yml       Postgres+pgvector and Redis
backend/app/             FastAPI app: main, db, models, schemas, scoring, rag, llm, outreach, tasks, worker
backend/ml/              train_model.py, model.joblib, metrics.json, data/
backend/docs/            6 LeadFlow CRM product docs used for RAG
backend/tests/           pytest suite
backend/seed.py          posts 30 sample leads
frontend/src/            React dashboard (App + 4 components + api.js)
LEARN.md                 every file and concept explained in simple English
```

## Notes and known limits

- **LLM model:** the brief specified `llama-3.3-70b-versatile`; Groq has retired it, so the default is `openai/gpt-oss-120b`. Switch with `LLM_MODEL` / `LLM_BASE_URL` / `LLM_API_KEY` in `.env` (works with OpenAI and Gemini's OpenAI-compatible endpoints).
- **Grounding check covers digits only.** A spelled-out number ("ten users") or an invented feature is not caught. It is also strict: numbers the lead wrote themselves get flagged and cause a regeneration.
- **Windows:** RQ's default worker needs `fork`, so `worker.py` uses `SimpleWorker` + a timer-based timeout. Use `127.0.0.1` rather than `localhost` for scripts: `localhost` tries IPv6 first and adds ~2 s per request.
- **Groq free tier** has a token-per-minute limit (~4–5 leads/min); the client waits out `429` responses and failed leads can be retried.
- `create_all` creates tables but does not migrate them; a real deployment would use Alembic.
