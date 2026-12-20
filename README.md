# Relay

[![Relay tests](https://github.com/HappyJeswani/PROMPT-OPTIMISER/actions/workflows/tests.yml/badge.svg)](https://github.com/HappyJeswani/PROMPT-OPTIMISER/actions/workflows/tests.yml)

Relay is a multi-provider LLM gateway built to sit between coding tools or applications and providers such as Anthropic, OpenAI, Gemini, Groq, and DeepSeek.

**Live product:** https://prompt-optimiser-iota.vercel.app

![Relay live landing page](docs/images/relay-live-dashboard.png)

## What it does

- Accepts Anthropic Messages, OpenAI Chat Completions, and Gemini-compatible request formats.
- Refines prompts and classifies request complexity before selecting a model.
- Falls back to the original prompt and heuristic routing if optimisation is unavailable or a configured budget is reached.
- Streams provider responses and exposes usage and routing metadata.
- Uses Firebase Authentication for dashboard users.
- Stores gateway-key SHA-256 hashes and usage/billing records.
- Provides reserve-and-settle usage accounting and Paddle Sandbox checkout/webhooks.
- Includes a Next.js dashboard and owner console.

## Stack

| Area | Technology |
|---|---|
| Backend | Python, FastAPI, SQLAlchemy 2, Pydantic |
| Database | PostgreSQL (Neon in the documented deployment) |
| Frontend | Next.js 16, React 19, TypeScript, Tailwind CSS |
| Authentication | Firebase Authentication |
| LLM providers | Anthropic, OpenAI, Gemini, Groq, DeepSeek |
| Billing | Paddle Sandbox |
| Hosting | Render (API), Vercel (frontend), Neon (PostgreSQL) |

## Architecture

```mermaid
flowchart LR
    Client["Coding tool or SDK"] --> Gateway["Relay FastAPI gateway"]
    Dashboard["Next.js dashboard"] --> Auth["Firebase Auth"]
    Dashboard --> Gateway
    Gateway --> Optimiser["Prompt refinement and\ncomplexity classification"]
    Optimiser -->|"Selected route"| Providers["LLM providers"]
    Providers -->|"Stream or response"| Gateway
    Gateway --> Database["PostgreSQL"]
    Gateway --> Paddle["Paddle Sandbox"]
    Gateway -->|Request telemetry| Dashboard
```

See [ARCHITECTURE.md](ARCHITECTURE.md) for request flow, data handling, API compatibility, and documented readiness limits.

## Quick start

### Backend

```bash
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env
uvicorn main:app --reload --port 8000
```

Open `http://localhost:8000/docs` for the interactive API documentation.

### Frontend

```bash
cd frontend
npm install
cp .env.example .env.local
npm run dev
```

Open `http://localhost:3000`.

## API examples

OpenAI-compatible request:

```bash
curl -X POST "http://localhost:8000/v1/chat/completions" \
  -H "Authorization: Bearer YOUR_RELAY_KEY" \
  -H "x-provider-api-key: YOUR_PROVIDER_KEY" \
  -H "Content-Type: application/json" \
  -d '{
    "model": "auto",
    "messages": [{"role": "user", "content": "Explain database indexes simply."}],
    "stream": false
  }'
```

Anthropic-compatible request:

```bash
curl -X POST "http://localhost:8000/v1/messages" \
  -H "x-api-key: YOUR_RELAY_KEY" \
  -H "x-provider-api-key: YOUR_PROVIDER_KEY" \
  -H "anthropic-version: 2023-06-01" \
  -H "Content-Type: application/json" \
  -d '{
    "model": "auto",
    "max_tokens": 512,
    "messages": [{"role": "user", "content": "Summarise this API in three bullets."}]
  }'
```

## Tests

Run the backend suite:

```bash
python -m unittest discover -s tests -p "test_*.py"
```

Run the routing evaluation:

```bash
python evals/run_model_routing_eval.py --help
```

Live routing evaluations are opt-in and billable; run them only with a configured gateway and provider credentials.

Run the frontend lint check:

```bash
cd frontend
npm run lint
npm run build
```

## Project evidence

- 155 automated tests in the repository.
- 43 REST endpoints across a 21-table schema.
- 18 frontend pages.
- Routing evaluation cases under `evals/`.
- Architecture and deployment guides.

## Honest limitations

- The checked-in Paddle configuration is a **Paddle Sandbox** environment, not evidence of a live commercial payment operation.
- Secret masking is pattern-based and partial, not comprehensive data-loss prevention.
- Provider keys are request-scoped and are not intentionally stored, but prompts and replies remain subject to each provider's policies.
- No database migration system is included; startup uses SQLAlchemy `create_all`.
- Successful requests with unusable provider usage data leave unresolved usage holds; automatic reconciliation is not implemented.
- There is no independent security audit, load-test evidence, production SLA, or certificate of production readiness.
- Gemini's native adapter has documented compatibility limits for tools, multimodal parts, safety settings, and structured schemas.
- Use only test or approved data until legal, privacy, security, and provider terms have been reviewed.

## Public case study

For a recruiter-focused overview, see [docs/CASE_STUDY.md](docs/CASE_STUDY.md).
