# SupportDesk AI

[Live application](https://supportdesk.phlpneo.com) · [API documentation](https://supportdesk.phlpneo.com/docs) · [Application CI](https://github.com/PHLP-Neo/supportdesk-ai/actions) · [Deployment runbook](docs/deployment.md) · [Release notes](docs/release-v1.0.0-rc.2.md)

SupportDesk is a support ticket application for multiple organisations. Customers can report a problem, follow its progress and read public replies. Agents can assign work, change priority and leave internal notes that customers cannot read.

## Try the live demo

The [live demo](https://supportdesk.phlpneo.com/) runs `v1.0.0-rc.2` and opens a temporary workspace without an account.

1. Click **Try live demo**.
2. In customer view, create a ticket. Try the title `Dashboard crashes when I open a saved report` and the description `Opening a saved report returns an HTTP 500 error. New reports still open normally.`
3. Click **Switch to agent view**.
4. Find the ticket you just created and click **View details**.
5. Under **Manage ticket**, click **Suggest category** and wait for the result. It took about 27 seconds in the release smoke test.
6. Review the suggestion, keep it or choose another category, then set **Priority** to **high** and click **Save changes**. The suggestion only becomes the saved category when you save it.
7. Under **Conversation**, enter a public reply and click **Post reply**. For example, `Thanks for reporting this. Does it happen with every saved report?`
8. Click **Switch to customer view** and reopen the same ticket. Confirm that the updated priority and public reply are visible.

Staff accounts can search published documentation and review editable AI drafts with citations. Public self-registration and visitor attachment uploads are disabled.

## Try the workflow locally

1. Sign in locally as `customer1.a@example.com`, create a ticket and refresh the page to check persistence.
2. Sign out and sign in as `agent.a@example.com`. Assign the ticket, change its priority and save. Open the history to see the changes grouped under one update.
3. Add a public reply and an internal note. Return as the original customer and check that only the public reply appears. The ticket is also hidden from `agent.b@example.com` in the other organisation.
4. As the first agent, open the same ticket in two tabs. Save a priority change in one tab, then try saving a different edit in the stale tab. The API returns HTTP 409. Reopening the details loads the saved version.

## How it works

```mermaid
flowchart LR
    Browser -->|HTTPS| Nginx
    Nginx -->|Static files| UI[React and TypeScript]
    Nginx -->|/api/v1| API[FastAPI]
    API -->|SQLAlchemy| DB[(PostgreSQL 17)]
```

- **Access control.** FastAPI checks the server-side session, organisation and ticket ownership. Customer queries exclude internal notes before pagination. Composite foreign keys prevent cross-organisation references.
- **Concurrent updates.** The database update requires the submitted ticket version to match the stored version. A successful edit increments the version and writes its audit event in the same transaction. A failed audit insert rolls back the edit.
- **Deployment.** Docker Compose runs the API and database on Oracle Cloud. Nginx serves the frontend and terminates HTTPS. A database restore and migration rehearsal preceded the public upgrade.

## Run locally from main

Use Docker Compose, Python 3.14 and Node.js 24. Run these commands from the repository root in Git Bash on Windows. On Linux or macOS use `source .venv/bin/activate` for activation.

```bash
python -m venv .venv
source .venv/Scripts/activate
python -m pip install -r requirements-test.txt
npm --prefix frontend ci
```

For a new checkout, copy `.env.example` to `.env`. Replace the database password and storage secret placeholders with separate local values. Add these settings for the Vite development server.

```dotenv
ALLOWED_ORIGINS='["http://127.0.0.1:5173","http://127.0.0.1:8001"]'
SESSION_COOKIE_SECURE=false
```

Start PostgreSQL and local SeaweedFS. Wait for the database to report healthy.

```bash
docker compose up -d db storage
docker compose ps
```

Apply migrations and choose a local demo password of at least 12 characters when prompted. Rerunning the seed preserves existing passwords.

```bash
python -m alembic upgrade head
python -m backend.seed_demo
docker compose up -d --build api
npm --prefix frontend run dev
```

Open [the local UI](http://127.0.0.1:5173) or [local API docs](http://127.0.0.1:8001/docs). Rebuild the API after backend changes.

## Test locally

Create the two isolated databases once on the local PostgreSQL service. Use the activated virtual environment.

```bash
docker compose exec -T db createdb -U supportdesk supportdesk_test
docker compose exec -T db createdb -U supportdesk supportdesk_e2e
```

Run the checks from the repository root. Playwright starts its own frontend and API on ports 5174 and 8002.

```bash
POSTGRES_DB=supportdesk_test python -m alembic upgrade head
POSTGRES_DB=supportdesk_test python -m pytest tests -q
npm --prefix frontend run build
npm --prefix frontend run lint
POSTGRES_DB=supportdesk_e2e python -m alembic upgrade head
POSTGRES_DB=supportdesk_e2e python -m backend.seed_e2e
cd frontend
npx playwright install chromium
npx playwright test
```

The v0.1.0 checks included 129 backend tests and four Chromium browser tests. GitHub Actions runs the backend, frontend and browser checks on pushes and pull requests. Deployment is manual.

## AI experiments

A TF-IDF and logistic regression classifier reached 81.3% accuracy and 0.580 macro-F1 on a 1,990-example development split of four GitHub issue categories. It identified only 13.3% of questions, so overall accuracy obscures a limitation relevant to ticket routing. The [experiments](experiments/) remain separate from the live workflow.

### Local semantic knowledge search

The staff search and reply-draft routes use keyword search by default. To try offline
semantic search locally, install the optional dependencies and prepare the current
publication using the same local FastEmbed model directory the API will use.

```powershell
python -m pip install -r backend/requirements-semantic.txt
$env:POSTGRES_DB = "supportdesk"
$env:KNOWLEDGE_EMBEDDING_MODEL_DIR = "C:/path/to/local/bge-small-en-v1.5-model"
$env:KNOWLEDGE_INDEX_DIR = "data/models/knowledge-index"
python -m backend.build_knowledge_index --organisation-id 1 --product-version fastapi-0124309 --model-dir "$env:KNOWLEDGE_EMBEDDING_MODEL_DIR" --output-dir "$env:KNOWLEDGE_INDEX_DIR"
```

Use the ID and product version of the publication you intend to serve. Restart a
local API process with both paths set. For local Vite on port 5173, the following
launch matches the existing development proxy on port 8001.

```powershell
$env:ALLOWED_ORIGINS = '["http://127.0.0.1:5173","http://localhost:5173"]'
python -m uvicorn backend.main:app --host 127.0.0.1 --port 8001 --workers 1
```

The model directory must contain the compatible FastEmbed ONNX export and tokenizer
files. Regenerate the index after publishing a new snapshot. Indexes are bound to
the model and exact published chunks in their organisation and version. Each API
process has one embedding slot and a two-second default deadline. Missing or stale
indexes, an occupied slot, and a failed or timed-out inference fall back to keyword
search. Inference that outlives the deadline retains its slot until it finishes.
