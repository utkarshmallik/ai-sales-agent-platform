# Build Brief: AI-Powered Sales Development Platform

> **How to use this:** create an empty folder `ai-sales-platform`, put this file inside it as `BRIEF.md`, open Claude Code in that folder and say:
> *"Read BRIEF.md and build Phase 1 only. Stop when Phase 1 works and tell me how to run it."*
> Then do the same for each next phase. Don't let it build everything in one go. You need to see and understand each piece.

---

## 1. What we are building (the story I tell in interviews)

Sales teams get hundreds of leads and waste time on the wrong ones. This platform:

1. Takes in a lead (name, company, source, message, activity data) through a REST API.
2. **Scores** it with a machine learning model: how likely is this lead to convert? (0–100)
3. **Classifies intent** with an LLM: pricing enquiry, demo request, support question, not interested, spam.
4. **Drafts a personalised outreach message** using **RAG**: it retrieves real facts from our product documents so the message never invents features or prices.
5. Does the slow LLM work in the **background** (Redis queue), so the API answers instantly.
6. Shows everything on a simple **React** dashboard: leads sorted by score, intent, and the drafted message.

## 2. Tech stack (every item must be used, nothing extra)

| Layer | Tool | Why |
| --- | --- | --- |
| Language | Python 3.11 | everything backend |
| API | FastAPI + Pydantic | REST endpoints, validation, auto docs at /docs |
| Database | PostgreSQL 16 with **pgvector** extension | leads, results AND document embeddings in one DB |
| ORM | SQLAlchemy 2.0 | Python classes ↔ tables |
| Queue | Redis + **RQ** (Redis Queue) | background jobs for LLM calls |
| ML | scikit-learn (Logistic Regression vs Random Forest), pandas, joblib | lead scoring model |
| Embeddings | sentence-transformers `all-MiniLM-L6-v2` (runs locally, free, 384 dims) | turn text into vectors |
| LLM | Groq API (free tier), model `llama-3.3-70b-versatile`, via one wrapper file `llm.py` | intent + message drafting. Wrapper must make it easy to switch to Gemini/OpenAI |
| Frontend | React (Vite) + plain CSS | dashboard |
| Infra | Docker Compose (postgres+pgvector, redis) | one command to start DBs |
| Tests | pytest | at least the API and the scoring |

Do **not** add LangChain, Celery, Kubernetes or anything not in this table. Keep code simple enough that a fresher can explain every file.

## 3. Folder structure

```
ai-sales-platform/
  BRIEF.md
  LEARN.md                 # written in Phase 7: explains every part in simple English
  README.md
  docker-compose.yml
  .env.example             # GROQ_API_KEY, DATABASE_URL, REDIS_URL
  backend/
    app/
      main.py              # FastAPI app + routes
      db.py                # engine, session
      models.py            # SQLAlchemy tables
      schemas.py           # Pydantic request/response models
      scoring.py           # loads ML model, scores a lead
      llm.py               # single place that calls the LLM
      rag.py               # chunk, embed, store, retrieve
      tasks.py             # RQ background jobs
      worker.py            # starts the RQ worker
    ml/
      train_model.py       # trains + compares models, saves model.joblib + metrics.json
      data/                # lead scoring dataset
    docs/                  # 4-6 product docs (markdown) for RAG
    tests/
  frontend/                # React (Vite)
```

## 4. Build phases (one at a time)

### Phase 1: Infrastructure + database
- `docker-compose.yml` with `pgvector/pgvector:pg16` and `redis:7`.
- SQLAlchemy models:
  - `leads`: id, name, email, company, source, message, total_visits, time_on_site, pages_per_visit, last_activity, created_at, status (`new` / `processing` / `done` / `failed`)
  - `lead_results`: lead_id (FK), score (float), score_label (hot/warm/cold), intent, intent_confidence, drafted_message, retrieved_chunk_ids, llm_latency_ms, created_at
  - `doc_chunks`: id, doc_name, chunk_text, embedding `vector(384)`
- Create tables on startup and enable the `vector` extension.
- **Done when:** `docker compose up -d` + `uvicorn app.main:app` runs and `/docs` opens.

### Phase 2: ML lead scoring
- Dataset: the public **"Lead Scoring" (X Education)** dataset from Kaggle (~9,000 leads, target column `Converted`). Download it into `ml/data/`.
- `train_model.py`:
  - Clean it: drop columns with >40% missing, fill the rest, treat "Select" as missing.
  - Use a small, explainable feature set that also exists in our `leads` table: Lead Source, TotalVisits, Total Time Spent on Website, Page Views Per Visit, Last Activity.
  - Pipeline: `ColumnTransformer` (OneHotEncoder for categories, StandardScaler for numbers) + model.
  - Train/test split 80/20 stratified. Compare **Logistic Regression** vs **Random Forest**. Report accuracy, precision, recall, F1, ROC-AUC for both.
  - Save the better model as `model.joblib` and all numbers to `metrics.json`.
  - Print the top 5 most important features.
- `scoring.py`: load model once, `score_lead(lead) -> (probability*100, label)` with hot ≥ 70, warm 40–69, cold < 40.
- **Done when:** `python ml/train_model.py` prints a comparison table and `metrics.json` exists.

### Phase 3: RAG over product documents
- Write 4–6 short markdown docs in `docs/` for a fictional SaaS product "LeadFlow CRM": pricing plans, features, integrations, onboarding, FAQ, security. Include specific numbers (prices, limits) so we can check the LLM doesn't invent them.
- `rag.py`:
  - `ingest()`: split docs into chunks of ~500 characters with 100 overlap, embed with sentence-transformers, store in `doc_chunks`.
  - `retrieve(query, k=3)`: embed the query, return top-k chunks by **cosine distance** using pgvector (`<=>` operator).
- Endpoint `POST /admin/ingest` and `GET /search?q=` to test retrieval.
- **Done when:** `/search?q=how much is the pro plan` returns the pricing chunk first.

### Phase 4: LLM intent + outreach (with grounding)
- `llm.py`: one function `chat(system, user, json_mode=False)`; reads key from `.env`; measures latency; retries once on error.
- Intent classification: LLM returns **JSON** `{"intent": one of [pricing, demo_request, support, not_interested, spam], "confidence": 0-1, "reason": "..."}`. Validate with Pydantic; if invalid JSON, retry once, then mark `unknown`.
- Outreach drafting: retrieve top-3 chunks for the lead's message, and prompt the LLM:
  *"Use ONLY the facts in CONTEXT. If the answer isn't in CONTEXT, say the team will follow up. Never invent prices or features."* Max 120 words. Skip drafting for `spam` and `not_interested`.
- **Hallucination check:** after drafting, check that every number (price, limit) in the message appears in the retrieved chunks. If not, regenerate once with a stricter prompt and log it.
- **Done when:** a test lead asking about pricing gets a message with the correct price from the docs.

### Phase 5: API + background jobs (Redis)
- Endpoints:
  - `POST /leads`: validate, save with status `new`, **enqueue** a job in RQ, return `202 Accepted` + lead id immediately.
  - `GET /leads`: list leads with results, sorted by score desc, filter by `label` and `intent`.
  - `GET /leads/{id}`: one lead + result.
  - `GET /stats`: count by label, by intent, average LLM latency.
- `tasks.process_lead(lead_id)`: status `processing`, then score, intent, draft, save result, status `done` (or `failed` with error).
- `worker.py` runs the RQ worker.
- `seed.py`: posts 30 realistic sample leads.
- **Done when:** posting a lead returns instantly and the result appears a few seconds later.

### Phase 6: React dashboard
- Vite + React, plain CSS, no UI library.
- Pages: leads table (name, company, score badge coloured hot/warm/cold, intent, status), click a row to see the drafted message and which doc chunks it used, plus a small form to add a lead and stats cards at the top.
- Polls `GET /leads` every 3 seconds.
- **Done when:** adding a lead in the UI shows it processing, then done.

### Phase 7: Tests, README, LEARN.md
- pytest: `POST /leads` returns 202, scoring returns a value between 0 and 100, retrieval returns k chunks, the intent JSON validator rejects bad output.
- README: architecture diagram (ASCII), how to run in 5 commands, the model comparison table from `metrics.json`, and screenshots placeholders.
- **LEARN.md** (most important for me): for every file explain in simple English *what it does, why it exists, and the 2–3 interview questions it answers*. Also explain: REST, FastAPI, Pydantic, SQLAlchemy, PostgreSQL vs MySQL, pgvector and cosine similarity, embeddings, chunking, RAG, Redis and why a queue, Logistic Regression vs Random Forest, precision vs recall, Docker Compose, React state and polling.

## 5. Rules for Claude Code
- Build **one phase at a time** and stop. After each phase, tell me exactly how to run and test it.
- Simple, readable code with comments explaining *why*, not just *what*.
- No secrets in code; use `.env`.
- If something in this brief is unclear, ask me instead of guessing.

## 6. Numbers to collect for my resume (fill after building)
- Dataset size used for the model: ____ leads
- Best model + ROC-AUC: ____
- Avg API response time for `POST /leads`: ____ ms vs avg LLM processing time ____ s
- % of drafted messages that passed the number-grounding check: ____
