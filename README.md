# AI-Powered CRM Platform

[![CI](https://github.com/manjunadh-3177/crm-ai-agent-system/actions/workflows/ci.yml/badge.svg)](https://github.com/manjunadh-3177/crm-ai-agent-system/actions/workflows/ci.yml)

A multi-tenant CRM in which five AI agents do the routine work of sales follow-up, and a person approves every message before it is sent.

- **New lead:** it is scored and researched, and an introduction is drafted.
- **Deal goes quiet or passes its close date:** it is flagged, a follow-up task is created, and an email is drafted.
- **Deal reaches the Proposal stage:** a proposal is written, with every figure taken from the database, plus a cover email.

Agents have no way to send anything. They put drafts in an approval queue.

## Quick start

You need Docker with Compose 2.24 or later.

```bash
docker compose up --build
```

Open http://localhost. The first start creates the database and a demo workspace. No accounts or API keys are needed: without an AI key the agents use built-in templates and rules, and email and SMS are recorded but not sent.

To turn on AI, copy `.env.example` to `.env`, set `LLM_PROVIDER`, `LLM_MODEL` and the matching API key, and start again. To remove all data, run `docker compose down -v`.

## Architecture

```mermaid
flowchart LR
    UI[React app] -->|REST, WebSocket| API[FastAPI]
    API --> DB[(PostgreSQL<br>row-level security)]
    API -->|jobs| Redis[(Redis)]
    Redis --> Worker[arq worker]
    Worker --> Graph[LangGraph workflows]
    Graph --> LLM[LLM gateway]
    Graph -->|compliance check| Queue[Approval queue]
    Queue -->|a person approves| Delivery[Delivery<br>second compliance check]
    Delivery --> Providers[Resend, Twilio]
```

| Agent | What it does |
| --- | --- |
| Lead Intelligence | Scores leads by fixed rules and summarizes what the CRM knows about them |
| Outreach | Writes introductions, follow-ups and nurture emails |
| Deal Coach | Judges deal health and picks the next best action |
| Proposal | Writes proposals. The model writes the prose, never the prices |
| Compliance | Checks consent, content, opt-out and postal address rules. Uses no model |

All workflows are in [`workflows.py`](Backend/app/ai/workflows.py). Each run is stored with a step-by-step trace, which the Agents page shows.

### Design decisions

- **Approval is a database row, not a paused process.** The graph ends when a draft is stored, so a restart loses nothing. An approval is valid for 24 hours; after that, the draft goes back to review.
- **Messages are not sent twice.** Delivery claims the row under a lock, and a job that dies while sending is marked as failed for a person to check instead of being retried automatically.
- **Tenants are separated twice.** Services filter by the team of the signed-in user, and PostgreSQL row-level security enforces the same rule if a query forgets to. The audit log, consent history and compliance results can only be added to.
- **The model is optional.** Scores, deal health, totals and compliance come from code. If a provider fails, the fallback provider and then a template take over. Each team has a daily limit on model calls.
- **Compliance rules are packs.** [`rules.py`](Backend/app/ai/compliance/rules.py) has a registry, so an industry can add its own rules to the universal pack.

### Layout

```
Backend/
  app/ai/          agents, workflows, compliance rules, LLM gateway
  app/services/    business logic
  app/routers/     HTTP and WebSocket endpoints (/api/v1, /docs)
  app/models/      tables
  app/providers/   email and SMS providers
  app/jobs.py      background jobs
  migrations/      schema, tenant role and row-level security
  tests/
Frontend/src/
  lib/             API client, cache, routing, forms
  components/      shared building blocks
  pages/           one file per page
```

## Development

Start PostgreSQL and Redis with `docker compose up -d postgres redis`, copy `.env.example` to `.env`, then:

```bash
# Backend, http://localhost:8000/docs
cd Backend
python3.12 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.lock -e ".[dev]"
alembic upgrade head
python -m scripts.seed_demo_data
uvicorn app.main:app --reload

# Worker, in a second terminal (optional: without it, jobs run inside the API)
arq app.workers.WorkerSettings

# Frontend, http://localhost:5173
cd Frontend
npm ci
npm run dev
```

Checks, which CI also runs:

```bash
cd Backend && ruff check . && mypy app && pytest
cd Frontend && npm run lint && npm run build
```

Tests that need a database use `acufycrm_test` and are skipped if it is missing. Create it with `docker compose exec postgres createdb -U postgres acufycrm_test`. The tests recreate its schema every time.

## Configuration

[`.env.example`](.env.example) describes every setting.

**Sign-in.** The demo signs every visitor in as an admin, so its ports are only open on your own machine. For real accounts, create a Single Page Application and an API in Auth0, then set `AUTH_DISABLED=false`, `AUTH0_DOMAIN`, `AUTH0_AUDIENCE` and `AUTH0_CLIENT_ID`. The first person to sign in gets a new workspace as its admin. Admins add people and change roles under Settings; a person joins the team when they sign in with the address you entered. Auth0 can also place new users in a team with the claim `https://acufycrm/team_id`.

**Email.** Set `EMAIL_PROVIDER=resend`, `RESEND_API_KEY` and `EMAIL_FROM`, then enter your postal address under Settings. Sending is blocked without it. `EMAIL_REDIRECT_TO` sends everything to one address, for trials.

**SMS.** Set `SMS_PROVIDER=twilio` and the `TWILIO_*` values, then run `python -m scripts.configure_twilio_webhook`. Incoming texts are checked against Twilio's signature, and STOP withdraws consent.

**Production.** `APP_ENV=production` refuses to start with sign-in disabled, without Auth0, with the default secret key, or without your public address in `PUBLIC_APP_URL`. Put a TLS proxy in front of the frontend container, and set strong database credentials before the first start.

## Known limits

- Reports add amounts in different currencies without converting them. The app warns when that happens.
- All teams share one Twilio number. STOP therefore applies to every contact with the sender's number.
- Adding a person does not send them an email, so tell them to sign in. An address that already has an account, even in another workspace, cannot be added.
- Booking a meeting adds it to the CRM calendar only. It does not sync with Google or Outlook; a calendar file can be downloaded.
- Lists are loaded in full and paged in the browser, which suits teams with thousands of records, not hundreds of thousands.
- Only AI calls have a limit, per team and day. Set a general request limit in the proxy.
- pgvector is available in the database image but is not used yet.
