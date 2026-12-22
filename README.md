# AFA Studio — AI Functional Application Assistant

AFA Studio helps analysts and developers turn unfamiliar source code into traceable explanations of application workflows, business rules, and enhancement impacts. It runs locally with hosted Supabase for PostgreSQL and authentication, and Ollama for generation and embeddings. Review generated analysis against its cited source before relying on it.

## Features

- Manage projects and membership with account approval and role-based access.
- Connect public GitHub and GitLab repositories, index a branch, and track its exact commit and analysis progress.
- Ask questions against completed snapshots and trace answers to source files and line ranges.
- Review proposed enhancements with separate confirmed, potential, proposed, and unknown findings.
- Export conversation, impact, application overview, business rules, and workflow reports as Word or PDF.
- Edit your own profile and manage your password through Supabase Auth.

## How it works

A PostgreSQL-backed worker validates and reads source from public repository branches, filters files, and stores indexed excerpts with 1,024-dimensional BGE-M3 embeddings. The API combines lexical and vector retrieval with bounded Python source relationship tracing. It uses eligible project snapshots, validates citation references, and returns insufficient evidence when appropriate.

| Layer | Technology |
| --- | --- |
| Web | React, Vite, JavaScript, Tailwind CSS |
| API and worker | Python 3.11, FastAPI, SQLAlchemy, Alembic |
| Storage and identity | Hosted Supabase PostgreSQL, pgvector, Supabase Auth |
| Local inference | Ollama, `qwen2.5-coder:3b`, `bge-m3` |
| Exports | python-docx, ReportLab |

## Prerequisites

Install Git, Docker with Docker Compose v2.24 or newer, and Ollama on the host. Create a hosted Supabase project. A machine with 8 GB RAM and an NVIDIA GPU with 4 GB VRAM was used for development. Allow several gigabytes of free disk space for models and Docker images. Native test commands also use Node.js 22, npm, and Python 3.11.

## Local setup

### 1. Clone and configure

```sh
git clone https://github.com/dhanushpojjalu/ai-functional-assistant.git
cd ai-functional-assistant
```

Copy `.env.example` to `.env` in the repository root. In PowerShell use `Copy-Item .env.example .env`. Set these values from your **own** Supabase project.

| Setting | Value |
| --- | --- |
| `DATABASE_URL` | Use **Connect → Session pooler**, port 5432, with your database password. Keep the connection string in `.env`. Percent-encode reserved characters in the password. The backend requires TLS. |
| `SUPABASE_URL` | The HTTPS project origin, in the form `https://<project-ref>.supabase.co`. |
| `SUPABASE_PUBLISHABLE_KEY` | The project's publishable key from its API Keys settings. |
| `APP_ORIGINS` | The default loopback origins support the documented local setup. The Compose frontend proxies API calls at the same origin. |
| `FRONTEND_BIND_ADDRESS` | Defaults to `127.0.0.1` for local access. |

In Supabase Auth, enable the Email provider and email confirmation. Set **Site URL** to `http://localhost:5173` for the dedicated local project and add `http://localhost:5173/auth/confirm` as an exact redirect. If using `127.0.0.1` in the browser, add its exact callback and use that host consistently for registration and confirmation. Configure an authorized SMTP sender if the project's default mail service cannot deliver to your test recipients. [Database connection](https://supabase.com/docs/guides/database/connecting-to-postgres) · [Redirect setup](https://supabase.com/docs/guides/auth/redirect-urls) · [SMTP setup](https://supabase.com/docs/guides/auth/auth-smtp)

### 2. Pull the models

Start Ollama on the host, then run:

```sh
ollama pull qwen2.5-coder:3b
ollama pull bge-m3
ollama list
```

Compose uses `http://host.docker.internal:11434` from the backend and worker. Docker Desktop provides that hostname. The native backend default is `http://127.0.0.1:11434`. Use a private host-to-container connection if using a Docker installation with different networking.

### 3. Migrate your database and start Compose

From the repository root, with Docker running:

```sh
docker compose build backend frontend
docker compose run --rm --no-deps backend alembic upgrade head
docker compose up -d --wait
docker compose ps
docker compose exec -T backend alembic current
docker compose exec -T backend python -m app.check_connections database auth
docker compose exec -T backend python -m app.check_connections ollama --inference
```

The initial migration enables pgvector in Supabase's `extensions` schema. The remaining migrations add the application tables, policies, and indexes. Use a dedicated Supabase project for setup. For an existing installation, review pending migrations and take a backup before applying them. The current head is `0009_profile_details`.

Open [AFA Studio](http://localhost:5173). API liveness is available at [localhost:8000/api/health](http://localhost:8000/api/health). Compose serves the built UI with a local Vite preview and API proxy. For editable frontend development, run `npm ci` and `npm run dev` in `frontend/` with the Compose frontend stopped and the backend running.

### 4. Bootstrap the first administrator

1. Open `http://localhost:5173/register`, register a dedicated administrator account, and open the verification email in the same browser profile. Sign in if the confirmation callback requests it.
2. In **Supabase Authentication → Users**, confirm the intended account's address is verified and copy its UUID.
3. Substitute its UUID in both positions below. Reload the workspace or select **Check account status** after the command succeeds.

```sh
docker compose exec -T backend python -m app.bootstrap_admin --user-id "<verified-user-uuid>" --confirm "<verified-user-uuid>"
```

The CLI is for first-admin setup on a trusted terminal. Other verified registrations require administrator approval.

## Use the workspace

1. Create a project and assign approved collaborators as needed.
2. Add a public GitHub or GitLab HTTPS repository and its branch. Validate the branch, start analysis, and wait for the completed commit.
3. Open **AI Assistant** to ask a question. Follow source links and check the cited lines.
4. Open **Impact Analysis** to assess one specific enhancement. Review existing behavior separately from proposed changes and unknowns.
5. Open **Documents** to generate, preview, and download a report in Word or PDF.

To stop the local application, use `docker compose stop`. Restart with `docker compose up -d --wait`. Hosted data remains in your Supabase project.

## Tests

From `backend/`, create a Python environment and run the independent tests:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m pytest -q
```

On macOS or Linux use `.venv/bin/python`. Database integration tests are opt-in. From a checkout configured for a dedicated test Supabase project, set `RUN_VECTOR_INTEGRATION=1`, `RUN_AUTH_DB_INTEGRATION=1`, and `RUN_PROJECT_DB_INTEGRATION=1` to include them. Apply migrations first and keep the indexing queue idle.

From `frontend/`, run `npm ci`, `npm run build`, and `node --test tests/profile-password.test.mjs`. The Windows Edge workspace smoke can run from the repository root with `node frontend/tests/workspace-smoke.mjs` while the Compose frontend is running. Set `EDGE_BINARY` to use a different Chromium executable and `SMOKE_ORIGIN` to choose the local URL.

## Security and usage terms

Keep the backend and Ollama off public networks. Keep private credentials in the ignored `.env` file and reserve LAN access for trusted local networks. The browser uses only the Supabase project URL and publishable key. Repository ingestion uses public branches. Project membership and resource ownership govern access to retrieved source, conversations, reports, and exports.

Use this build for supervised local research or evaluation. The configured Qwen2.5-Coder 3B model carries the Qwen Research License and requires separate permission or a suitably licensed replacement for commercial use. BGE-M3 is MIT-licensed. The repository has no project-wide source-code license. Third-party terms apply to their respective components. [Third-party notices](THIRD_PARTY_NOTICES.md) · [Qwen Research License](https://huggingface.co/Qwen/Qwen2.5-Coder-3B-Instruct/blob/main/LICENSE) · [BGE-M3 model card](https://huggingface.co/BAAI/bge-m3)


## High-Level Architecture

```mermaid
flowchart TD
    U[Analyst or developer] --> UI[React workspace]
    UI --> AUTH[Supabase Auth]
    UI --> API[FastAPI backend]
    API --> DB[(Supabase PostgreSQL and pgvector)]
    DB --> W[Repository indexing worker]
    REPO[Public GitHub or GitLab branch] --> W
    W --> EMB[Ollama BGE-M3 embeddings]
    EMB --> W
    W --> DB
    API --> RET[Hybrid retrieval and source tracing]
    DB --> RET
    RET --> LLM[Ollama Qwen2.5-Coder]
    LLM --> API
    API --> UI
    API --> EXP[Word and PDF exports]
```

The worker indexes a selected repository commit and persists searchable source excerpts. The API retrieves relevant evidence and follows bounded source relationships before generating answers with the local model. Citations are validated against the indexed snapshot, and insufficient evidence is reported when appropriate. Project membership controls access to analysis and exports.


## Continuous integration

[![Application CI](https://github.com/dhanushpojjalu/ai-functional-assistant/actions/workflows/ci.yml/badge.svg)](https://github.com/dhanushpojjalu/ai-functional-assistant/actions/workflows/ci.yml)

GitHub Actions checks the independent Python test suite, frontend production build, and profile-password tests on each main-branch push or pull request. Live Supabase, Ollama inference, and browser smoke tests remain opt-in local checks; the CI workflow does not use private project credentials.

## Reviewer walkthrough

Use a small public sample repository and a dedicated local installation. Create a project, index the repository, ask a question about a documented workflow, inspect the cited source lines, then run an enhancement-impact analysis. Try an unsupported question and check that the response reports insufficient evidence. Review source evidence before relying on generated results.
