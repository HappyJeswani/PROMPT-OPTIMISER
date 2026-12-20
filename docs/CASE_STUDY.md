# Relay — Public Case Study

**Live application:** https://prompt-optimiser-iota.vercel.app

![Relay live landing page](images/relay-live-dashboard.png)

## Problem

Applications frequently send every request to a flagship model, even when a smaller or cheaper model could satisfy it. A gateway was needed that could centralise API compatibility, prompt optimisation, routing, usage accounting, authentication, and key management without forcing each coding tool to integrate every provider independently.

## Solution

Relay is a full-stack LLM gateway that accepts common provider-style request formats, refines eligible prompts, estimates complexity, routes each request to a suitable provider/model, and returns either a streamed or ordinary response.

The implementation includes:

- Anthropic Messages compatibility.
- OpenAI Chat Completions compatibility.
- Gemini native and OpenAI-compatible paths.
- Pattern-based prompt masking and optimisation.
- Complexity-aware model routing.
- Reserve-and-settle usage accounting.
- Per-key rate limiting and a monthly optimisation budget.
- Firebase-protected customer and owner dashboards.
- Provider and gateway key handling.
- Privacy-oriented response logging.

## Engineering decisions

### One gateway, multiple API formats

The gateway translates supported provider formats into one internal pipeline, allowing applications and coding tools to use familiar APIs while the backend can change the final routed model.

### Cost-aware routing

Groq performs prompt analysis and complexity classification. If optimisation is unavailable, configuration is invalid, or the monthly optimiser budget is reached, Relay continues with the original prompt and heuristic routing instead of failing the request.

### Request-scoped provider keys

Provider keys are supplied by the caller for model discovery and inference and are not saved in the application database as raw values. Relay gateway keys are stored as SHA-256 hashes.

### Billing ledger

Before inference, Relay reserves an estimated wallet amount. After inference, it settles against provider-reported token usage. If usable usage is not returned, the system records a pending hold; this is intentionally visible rather than silently treating the hold as resolved.

## Architecture

```mermaid
flowchart TB
    CLI["Claude Code / SDK / application"] -->|Provider-compatible request| Gateway["Relay FastAPI gateway"]
    Browser["Browser dashboard"] -->|Firebase token| Gateway
    Browser --> Firebase["Firebase Authentication"]
    Gateway --> Mask["Secret-pattern masking"]
    Mask --> Analyse["Groq prompt refinement\nand complexity analysis"]
    Analyse --> Router["Heuristic or model router"]
    Router --> Anthropic["Anthropic"]
    Router --> OpenAI["OpenAI"]
    Router --> Gemini["Gemini"]
    Router --> Groq["Groq"]
    Router --> DeepSeek["DeepSeek"]
    Anthropic --> Gateway
    OpenAI --> Gateway
    Gemini --> Gateway
    Groq --> Gateway
    DeepSeek --> Gateway
    Gateway --> Neon["PostgreSQL / Neon"]
    Gateway --> Paddle["Paddle Sandbox"]
    Gateway --> Render["Render API"]
    Browser --> Vercel["Vercel frontend"]
```

Full technical details: [ARCHITECTURE.md](../ARCHITECTURE.md)

## Evidence

- 155 automated tests.
- 43 REST endpoints.
- 21-table application schema.
- 18 dashboard pages.
- Routing evaluation harness with labelled cases.
- Live deployment on Vercel.
- API, architecture, and deployment guides.

## Verification

```bash
python -m unittest discover -s tests -p "test_*.py"
cd frontend && npm run lint && npm run build
```

## Current limitations

- Paddle is configured for **Sandbox**, not production billing.
- Secret masking is partial and may miss sensitive values.
- No database migration framework or independently established load capacity is present.
- No independent security audit or production SLA exists.
- The repository has no documented account or usage-record retention/deletion policy.
- The native Gemini adapter does not support every Gemini feature.
- Provider policies and retention behavior may differ and cannot be controlled by Relay.

These boundaries are deliberate: this case study describes implemented and deployed functionality without presenting the project as a certified or audited production platform.
