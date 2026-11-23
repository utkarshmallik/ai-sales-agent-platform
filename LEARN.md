# LEARN.md: understanding every part of this project

This file explains the project in simple English: first the big picture, then **every file** (what it does, why it exists, and interview questions it answers), then **every concept** the interview may touch.

---

## 1. The big picture in 60 seconds (your interview pitch)

> "Sales teams waste time on leads that will never buy. I built a platform where a lead arrives through a REST API, and in the background it gets a **conversion score** from a Random Forest model trained on 9,240 real leads (ROC-AUC 0.85), an **intent label** from an LLM returning validated JSON, and a **personalised reply** written with **RAG**: we retrieve the most relevant product-doc chunks from pgvector and the LLM may only use those facts. A code-level check then verifies every number in the reply exists in the retrieved docs, and regenerates if not; 100% of drafts passed. The API answers in ~60 ms because the 2-second AI work runs in a Redis queue, and a React dashboard polls for results."

### What happens when a lead arrives (the flow)

1. The browser (or any client) sends `POST /leads` with JSON.
2. **FastAPI** checks it with **Pydantic** (valid email, known source, no negative numbers…). Bad input gets `422`.
3. The lead is saved in **PostgreSQL** with `status = "new"`.
4. A job `process_lead(lead_id)` is pushed onto a **Redis** list by **RQ**. The API replies `202 Accepted` right away.
5. A separate **worker** process takes the job and:
   - scores the lead with the saved **scikit-learn** pipeline → e.g. 85.1, "hot";
   - asks the **LLM** for the intent as JSON → `{"intent": "pricing", "confidence": 0.99, ...}`;
   - turns the lead's message into an **embedding** and asks **pgvector** for the 3 closest doc chunks;
   - sends those chunks + the lead to the LLM with strict rules → a draft email;
   - checks every number in the draft against the chunks; regenerates once if any is missing;
   - saves everything in `lead_results` and sets `status = "done"`.
6. The **React** dashboard calls `GET /leads` every 3 seconds and shows the update.

---

## 2. Every file explained

### `docker-compose.yml`
- **What:** Starts two containers: `pgvector/pgvector:pg16` (Postgres with the vector extension built in) and `redis:7`. Each has a healthcheck; Postgres data lives in a named volume.
- **Why:** One command (`docker compose up -d`) gives every developer the exact same database versions, without installing them on Windows.
- **Interview questions:**
  - *What's the difference between an image and a container?* An image is the read-only template (like a class); a container is a running instance of it (like an object).
  - *Why a named volume?* Containers are disposable. The volume keeps the database files when the container is removed (`docker compose down`); `down -v` deletes them too.
  - *What does the healthcheck do?* Docker runs `pg_isready` / `redis-cli ping` repeatedly and marks the container "healthy" only when it really accepts connections; `--wait` waits for that.

### `.env.example` (and your private `.env`)
- **What:** Lists every setting: database user/password, `DATABASE_URL`, `REDIS_URL`, `GROQ_API_KEY`, optional `LLM_*` overrides.
- **Why:** Secrets must never be in code or git. `.env` is git-ignored; `.env.example` shows teammates which variables to set.
- **Interview questions:**
  - *How do you handle secrets?* Environment variables loaded from a git-ignored `.env` in development; a secrets manager (AWS Secrets Manager, Vault) in production.
  - *What if a key leaks?* Revoke/rotate it immediately at the provider, then check usage logs.

### `backend/requirements.txt`
- **What:** Every Python package with an exact version, grouped by phase with a comment saying why it's needed.
- **Why:** Same versions on every machine = "works on my machine" problems disappear.
- **Interview question:** *Why pin versions?* A new release can change behaviour (e.g. RQ 3.0 changed APIs). Pinning makes builds reproducible; you upgrade on purpose, not by accident.

### `backend/app/db.py`
- **What:** Loads `.env`, creates **one** SQLAlchemy `engine` (a pool of connections), `SessionLocal` (makes sessions), `Base` (parent of all table classes) and `get_db()` (one session per request, always closed).
- **Why:** All database connection logic in one place.
- **Interview questions:**
  - *Engine vs session?* The engine manages connections (create once). A session is one unit of work / one transaction (create per request).
  - *Why `yield` in `get_db`?* FastAPI runs the code before `yield` before the request and the `finally` after it, so the session is closed even if the request crashes.
  - *What is connection pooling?* Keeping database connections open and reusing them, because opening a new one each time is slow.

### `backend/app/models.py`
- **What:** The three tables as Python classes: `Lead`, `LeadResult`, `DocChunk`.
  - `leads.status` has a **CHECK constraint**: only `new/processing/done/failed` allowed.
  - `lead_results.lead_id` is a **foreign key** to `leads.id`, `unique` (one result per lead), `ON DELETE CASCADE`.
  - `retrieved_chunk_ids` is a Postgres **array**; `doc_chunks.embedding` is `vector(384)`.
- **Why:** The ORM lets us work with objects (`lead.status = "done"`) instead of writing SQL strings, and defines the schema in one place.
- **Interview questions:**
  - *What is an ORM, and a downside?* Object-Relational Mapper: maps classes to tables. Downside: it can hide inefficient queries (like the N+1 problem) if you don't watch the SQL.
  - *Why put rules (CHECK, FK, unique) in the database and not only in Python?* The database is the last line of defence: any other script or service writing to it must also obey the rules.
  - *Why store chunk ids on the result?* Traceability: we can show and audit exactly which facts the LLM was given.

### `backend/app/schemas.py`
- **What:** Pydantic models describing the API's input and output: `LeadCreate` (input rules), `LeadOut` / `LeadResultOut` / `Stats` (output shape), `IntentResult` (validates the LLM's JSON), `ChunkResult` / `ChunkOut`.
- **Why:** Validation and documentation for free. FastAPI rejects bad input with 422 and draws `/docs` from these.
- **Interview questions:**
  - *Why are schemas separate from models?* Models = how data is **stored**; schemas = what the API **accepts and returns**. You often don't want to expose every column, or accept every column from users (e.g. `status`, `id`).
  - *How do you restrict `source` to known values?* `Literal[...]`: the same categories the ML model was trained on, so it never receives values it can't use.
  - *What does `from_attributes=True` do?* Lets Pydantic read attributes from SQLAlchemy objects, not just dict keys.

### `backend/app/main.py`
- **What:** The FastAPI app. On startup (`lifespan`) it enables the `vector` extension and creates tables. Routes: `POST /leads` (202), `GET /leads`, `GET /leads/{id}`, `POST /leads/{id}/retry`, `GET /stats`, `POST /admin/ingest`, `GET /search`, `GET /chunks`, `GET /health`.
- **Why:** The single entry point for every client.
- **Interview questions:**
  - *Why commit the lead BEFORE enqueuing?* Otherwise the worker might pick up the job before the row exists in the database.
  - *How do you avoid the N+1 query problem in `GET /leads`?* A single `LEFT JOIN` with `contains_eager`, instead of 1 query for leads + 1 per lead for its result.
  - *Why LEFT (outer) join?* So leads with no result yet (still processing) are included.

### `backend/ml/train_model.py`
- **What:** Loads the 9,240-lead CSV, treats "Select" as missing, drops 7 columns that are >40% empty, keeps 5 features, builds a `Pipeline` (imputers → `StandardScaler`/`OneHotEncoder` → model), trains Logistic Regression and Random Forest on a stratified 80/20 split, prints the comparison table and top-5 features, saves the best (by ROC-AUC) to `model.joblib` and numbers to `metrics.json`.
- **Why:** Reproducible training: anyone can re-run it and get the same model (fixed `random_state`).
- **Interview questions:**
  - *Why only 5 features?* They are the only ones our API actually receives. A model trained on columns we never get in production is useless.
  - *What is data leakage, and how does the Pipeline prevent it?* Leakage = information from the test set influencing training (e.g. scaling with the mean of ALL data). The Pipeline learns imputation/scaling/encoding from training data only.
  - *Why `handle_unknown="ignore"`?* A source the model never saw (e.g. "LinkedIn") becomes all zeros instead of crashing the API.

### `backend/ml/model.joblib` and `metrics.json`
- **What:** The saved pipeline (6.8 MB) and the evaluation numbers.
- **Why:** Train once, load many times. `metrics.json` documents performance for the README and your resume.
- **Interview question:** *Why save the whole pipeline, not just the model?* So preprocessing at prediction time is exactly identical to training (no "training/serving skew").

### `backend/app/scoring.py`
- **What:** Loads the model once (`@lru_cache`), maps our field names to the dataset's column names, returns `(probability × 100, label)` with hot ≥ 70, warm 40–69, cold < 40.
- **Why:** Keeps ML details out of the API and the worker; both just call `score_lead(lead)`.
- **Interview questions:**
  - *Why `lru_cache` on `load_model`?* Loading from disk takes time; caching means it happens once per process.
  - *Why output a probability, not just yes/no?* Sales needs a **ranking**; a probability lets us sort and set business thresholds (hot/warm/cold).

### `backend/docs/*.md` (6 files)
- **What:** Fictional "LeadFlow CRM" docs: pricing ($19 / $49 / $99), features, integrations, onboarding, FAQ, security, all with specific numbers.
- **Why:** The "ground truth" for RAG. Concrete numbers make hallucinations easy to detect.
- **Interview question:** *How would this work with real company docs?* Same pipeline: re-run ingest whenever docs change; for large sets, ingest incrementally and add an HNSW index.

### `backend/app/rag.py`
- **What:** `chunk_text()` (500-char sliding window, 100 overlap, never cuts a word), `embed()` (sentence-transformers, normalised vectors), `ingest()` (delete old chunks, embed all in one batch, save), `retrieve()` (`ORDER BY embedding <=> query LIMIT k`).
- **Why:** Retrieval is the "R" in RAG: finding the few facts that matter for this lead.
- **Interview questions:**
  - *Why delete before ingest?* So running ingest twice doesn't create duplicates (the operation is "idempotent").
  - *Why embed in one batch?* The model processes many texts at once far faster than one at a time.
  - *What does `<=>` compute?* Cosine distance in pgvector (0 = same meaning).

### `backend/app/llm.py`
- **What:** One function, `chat(system, user, json_mode=False) -> (text, latency_ms)`. Uses the OpenAI-compatible HTTP API; provider/model/key come from `.env`. Retries once on network/5xx errors, waits out 429 rate limits (up to 3 times, using `Retry-After`), stops immediately on other 4xx.
- **Why:** Every LLM call in one place. When Groq retired the brief's model, the fix was one line.
- **Interview questions:**
  - *How would you switch to OpenAI or Gemini?* Change `LLM_BASE_URL`, `LLM_MODEL`, `LLM_API_KEY` in `.env`; no code changes.
  - *Why not retry a 401/404?* A wrong key or unknown model will fail again; retrying only wastes time and quota.
  - *What is temperature?* Randomness of the output. Low (0.2) = more predictable, factual text.

### `backend/app/outreach.py`
- **What:** `classify_intent()` (JSON mode + Pydantic validation, retry once, else `unknown`), `draft_outreach()` (skip spam/not_interested → retrieve 3 chunks → prompt with CONTEXT → draft → `find_ungrounded_numbers()` → regenerate once with a stricter prompt and log), and a demo you can run with `python -m app.outreach`.
- **Why:** All "AI behaviour" lives here, separate from the HTTP wrapper and from the job orchestration.
- **Interview questions:**
  - *How do you reduce hallucinations?* Retrieval (give facts), instructions (use ONLY CONTEXT, low temperature), and **verification in code** (numbers must appear in chunks).
  - *Limits of your check?* Digits only: "ten users" or an invented feature passes; numbers the lead wrote themselves cause false alarms. Next step: an LLM-as-judge or claim-by-claim checking.
  - *Why skip drafting for spam and not_interested?* Cost, and replying to "stop emailing me" damages trust (and may break anti-spam rules).

### `backend/app/tasks.py`
- **What:** Creates the Redis connection and the `leads` queue; `enqueue_lead(lead_id)`; `process_lead(lead_id)`: processing → score → intent → draft → save → done, or rollback → failed + error message → re-raise.
- **Why:** The background job, the slow part that must not block the API.
- **Interview questions:**
  - *Why pass `lead_id`, not the lead object?* Tiny payload; the worker reads fresh data; Postgres stays the single source of truth.
  - *Why commit "processing" immediately?* So the dashboard shows progress while the slow part runs.
  - *Why rollback before marking failed?* To throw away half-written results, so the database is never left in a mixed state.

### `backend/app/worker.py`
- **What:** Pre-loads the ML and embedding models, then runs an RQ worker on the `leads` queue forever. On Windows it uses `SimpleWorker` + `TimerDeathPenalty` (no `fork`, no `SIGALRM` on Windows).
- **Why:** Jobs need a process to run them; it's separate from the API so each can scale independently.
- **Interview questions:**
  - *How do you process faster?* Start more workers (more terminals, containers or machines). The API doesn't change.
  - *What does the job timeout do?* Kills a job stuck longer than 120 s so one hung LLM call can't block the worker forever.

### `backend/seed.py`
- **What:** Posts 30 hand-written leads (pricing, demo, support, vague, not interested, spam) and prints each POST's time.
- **Why:** Realistic demo data and real timing numbers.
- **Interview question:** *Why `127.0.0.1` not `localhost`?* On Windows, `localhost` tries IPv6 first; uvicorn listens on IPv4 only, so every request paid a ~2 s fallback. Measuring each step separately found it.

### `backend/tests/` and `backend/pytest.ini`
- **What:** 28 tests. `test_api.py` (202 + job queued, 422 on bad input, 404), `test_scoring.py` (0–100, label matches thresholds, engaged > cold), `test_rag.py` (k chunks nearest-first, pricing question finds `$49`, chunk size/overlap), `test_outreach.py` (intent validator accepts good / rejects 6 kinds of bad output, grounding check).
- **Why:** Proof that the pieces work, and a safety net when you change code.
- **Interview questions:**
  - *What is mocking and why did you use it?* Replacing a real dependency with a fake. `monkeypatch` swaps `enqueue_lead`, so the API test needs no Redis and no LLM: fast, free and deterministic.
  - *Unit vs integration test?* Unit = one function alone (`parse_intent`); integration = several parts together (API + real Postgres).
  - *What is `parametrize`?* Run one test function with many inputs, each reported separately.

### `frontend/package.json` and `vite.config.js`
- **What:** 4 packages (react, react-dom, vite, the React plugin). Vite serves on :5173 and **proxies** `/api/*` → `http://127.0.0.1:8000`.
- **Why:** Fast dev server with hot reload; the proxy means the browser sees one origin, so no CORS setup is needed.
- **Interview question:** *What is CORS?* A browser rule: a page from origin A can't read responses from origin B unless B allows it with headers. Our proxy makes everything look like origin A.

### `frontend/src/main.jsx`, `App.jsx`, `api.js`, `components/*`
- **`main.jsx`:** mounts `<App />` into `<div id="root">`.
- **`App.jsx`:** owns shared state (`leads`, `stats`, `filters`, `selectedId`, `error`); `useEffect` fetches immediately then every 3 s and **clears the timer** on re-run.
- **`api.js`:** every `fetch` call in one place; converts FastAPI errors (incl. 422 lists) into readable messages.
- **`StatsCards.jsx`:** six summary cards from `/stats`.
- **`LeadsTable.jsx`:** the leads table, label/intent filters, coloured score badges; clicking a row selects it.
- **`LeadForm.jsx`:** controlled inputs, one `handleChange`, POSTs a lead and opens it so you can watch it process.
- **`LeadDetail.jsx`:** one lead's status, score, intent, drafted message, grounding badges, retry button, and the RAG chunks used (fetched only when the chunk ids change).
- **`index.css`:** plain CSS with colour variables; layout stacks on small screens.
- **Interview questions:**
  - *Props vs state?* State = data a component owns and can change (`useState`). Props = data passed down from a parent (read-only for the child).
  - *What is a controlled input?* Its value comes from React state and every keystroke updates the state. React is the single source of truth.
  - *Why the `key` prop in lists?* Lets React match list items between renders, so it updates only what changed.

---

## 3. Every concept explained

### REST
A style for web APIs: everything is a **resource** with a URL (`/leads`, `/leads/42`), and HTTP **verbs** say what to do: `GET` read, `POST` create, `PUT/PATCH` update, `DELETE` remove. Status codes say what happened: `200` OK, `201` created, **`202` accepted (processing later)**, `404` not found, `409` conflict, `422` invalid input, `429` too many requests, `5xx` server error. REST is **stateless**: each request carries everything needed; the server doesn't remember previous requests.

### FastAPI
A Python web framework. You write normal functions with type hints; FastAPI turns them into endpoints, validates input with Pydantic, converts output to JSON, and generates interactive docs at `/docs`. It supports async, and runs normal (`def`) endpoints in a thread pool so they don't block each other. Runs on **uvicorn** (an ASGI server).

### Pydantic
Data validation with Python type hints. `class LeadCreate(BaseModel): total_visits: int = Field(ge=0)` means "must be an integer ≥ 0"; anything else raises a clear error. We use it in two directions: validating **user input** (API) and validating **LLM output** (intent JSON), both untrusted.

### SQLAlchemy
The ORM: tables as classes, rows as objects. 2.0 style uses `Mapped[int]` type hints and `select(Lead).where(...)`. The **session** tracks changes and writes them in one transaction on `commit()`; `rollback()` undoes uncommitted changes.

### PostgreSQL vs MySQL
Both are reliable open-source relational databases. We chose Postgres because of **extensions**, especially **pgvector**, which lets us store embeddings and do similarity search **in the same database** as our leads (one system, one backup, real transactions, joins). Postgres also has richer types (arrays, JSONB) and strict standards-following. MySQL is very common for simple web apps and read-heavy workloads; for our vector + relational mix, Postgres is the natural fit.

### Embeddings
A model (`all-MiniLM-L6-v2`) turns text into a list of **384 numbers** that capture its *meaning*. Texts with similar meaning get vectors pointing in similar directions, even with different words: "how much does it cost" lands near "$49 per user per month". It runs locally on CPU, free.

### pgvector and cosine similarity
pgvector adds a `vector(n)` column type and distance operators to Postgres. **Cosine similarity** measures the angle between two vectors: 1 = same direction (same meaning), 0 = unrelated. pgvector's `<=>` returns **cosine distance = 1 − similarity**, so **smaller is closer**. `ORDER BY embedding <=> :query LIMIT 3` = "the 3 most similar chunks". For millions of rows you add an **HNSW** index for fast approximate search.

### Chunking
Splitting documents into small pieces before embedding. One vector per chunk = the average meaning of that chunk, so:
- **too big** → many topics mixed, the vector is vague, matches nothing strongly, and fills the prompt with noise;
- **too small** → facts lose context ("it costs $49": what costs $49?).
We use ~500 characters (one paragraph) with **100 characters of overlap**, so a fact cut at a boundary still appears whole in a neighbouring chunk. We saw the trade-off live: the HubSpot chunk mixed Zapier + migration and ranked 2nd instead of 1st. Splitting on headings would fix it.

### RAG (Retrieval-Augmented Generation)
Instead of trusting what the LLM "remembers", we **retrieve** relevant facts and put them in the prompt as CONTEXT, then the LLM **generates** an answer from them.
1. Index: chunk docs → embed → store (done once, `/admin/ingest`).
2. Retrieve: embed the lead's message → top-3 chunks by cosine distance.
3. Generate: prompt = rules + CONTEXT + lead → draft.
4. (Ours) Verify: every number in the draft must be in CONTEXT.
Benefits: up-to-date facts without retraining, smaller prompts, and **traceability** (we store which chunks were used).

### Redis, and why a queue
**Redis** is an in-memory data store: extremely fast, used for caches, counters and queues. **RQ** stores jobs as entries in a Redis list; workers pop and run them.
Why a queue instead of calling the LLM inside `POST /leads`:
- **Speed:** the API replies in ~60 ms instead of ~2 s (or 20 s+ when rate-limited).
- **Bursts:** 30 leads at once don't tie up 30 web threads; extra work waits in Redis.
- **Rate limits:** a worker can go at the provider's pace (we hit Groq's 8,000 tokens/min).
- **Reliability:** if the LLM fails, the lead is already saved; the job is `failed` with an error and can be retried.
- **Scaling:** add workers without touching the API.

### Logistic Regression vs Random Forest
- **Logistic Regression:** a weighted sum of features passed through a sigmoid to give a probability. Fast, small, **explainable** (each coefficient says how a feature changes the odds), but only draws straight-line (linear) boundaries.
- **Random Forest:** hundreds of decision trees, each trained on a random sample of rows and features; they **vote**. Captures non-linear patterns and feature interactions, robust to outliers, but bigger and harder to explain.
- **Ours:** RF 0.850 vs LR 0.846 ROC-AUC, a tiny difference. In a real business, with this small gap, LR's explainability might win; we followed the brief and saved the higher score.

### Precision vs recall (for lead scoring)
- **Precision (0.75):** "When we say a lead will convert, how often are we right?" Low precision = reps waste calls on bad leads.
- **Recall (0.74):** "Of all leads that really convert, how many did we catch?" Low recall = good leads ignored = lost revenue.
- **F1:** a balance of both. **Accuracy** is misleading with imbalance (62% don't convert).
- **ROC-AUC (0.85):** "Pick one converter and one non-converter: how often does the model score the converter higher?" Measures **ranking**, which is what a sorted lead list needs, so we chose models by it.
- Lowering the threshold catches more converters (recall ↑) but adds false alarms (precision ↓).

### Docker Compose
A YAML file describing several containers (services), their ports, environment variables, volumes and healthchecks. `docker compose up -d` starts them all in the background, on a shared private network. It gives the whole team identical infrastructure in one command.

### React state and polling
- **State (`useState`):** data that, when changed with its setter, makes React re-render the component. Never modify state directly; always call the setter.
- **Effects (`useEffect`):** code that runs after render, for "side effects" like fetching data or timers. The dependency list (`[filters]`) says when to re-run; the returned function cleans up (we clear the interval).
- **Polling:** asking the server every 3 s "anything new?". Simple and robust (it recovered by itself when the API restarted). The alternative is **push** (WebSockets / Server-Sent Events): instant and more efficient for many users, but more complex.

---

## 4. Numbers for your resume

| Item | Value |
|---|---|
| Dataset size for the model | **9,240 leads** (X Education, Kaggle) |
| Best model | **Random Forest, ROC-AUC 0.850** (vs Logistic Regression 0.846) |
| `POST /leads` response time | **~60 ms** (202 Accepted) |
| LLM processing per lead | **~1.9 s** total job, LLM ≈ 1.7 s |
| Drafts passing the number-grounding check | **100%** (20/20; 95% on first pass, 1 fixed by regeneration) |
| Tests | **28 pytest tests** (API, ML scoring, RAG retrieval, LLM-output validation) |

## 5. Real problems you solved (great "tell me about a challenge" stories)

1. **Retired LLM model:** Groq returned 404 for `llama-3.3-70b-versatile`. Because every call went through `llm.py`, switching to `openai/gpt-oss-120b` was a config change.
2. **The 2-second POST that wasn't the API's fault:** timing each step showed `localhost` → IPv6 → 2 s fallback on Windows; `127.0.0.1` took 28 ms.
3. **Rate limits:** Groq's free tier (8,000 tokens/min) failed 2 of 30 jobs. Fix: honour `Retry-After` for 429s and add a retry endpoint. The queue design made waiting harmless.
4. **Grounding check in the wild:** it caught a draft repeating the lead's "30,000 contacts" (not in docs) and regenerated with the correct "50,000 rows" limit. It also showed a limit: under pressure the model wrote "ten users" in words to avoid digits.
5. **Windows + RQ:** the default worker needs `fork`/`SIGALRM`; used `SimpleWorker` with a timer-based timeout.
