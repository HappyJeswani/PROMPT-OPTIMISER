# Relay Gateway: Current Architecture

This overview describes the current code and checked-in deployment configuration. It is not a security certification, an independent audit, a deployment attestation, or evidence that a particular user load is supported. Confirm live hosting settings and provider terms before relying on it.

## Request and account flow

```mermaid
flowchart LR
    Client["Claude Code, an application, or an SDK"]
    Dashboard["Next.js dashboard (Vercel)"]
    Gateway["FastAPI gateway (Render)"]
    Groq["Groq API<br/>prompt analysis, refinement, and classification"]
    ModelProvider["Selected model provider<br/>Anthropic, OpenAI, Gemini, DeepSeek, or Groq"]
    Database["PostgreSQL<br/>Neon is the documented deployment"]
    Firebase["Firebase Authentication"]
    Paddle["Paddle<br/>configured for Sandbox"]

    Client -->|"Gateway key + provider key"| Gateway
    Gateway -->|"Masked input text"| Groq
    Groq -->|"Refined text + complexity"| Gateway
    Gateway -->|"Refined request + provider key"| ModelProvider
    ModelProvider -->|"Response or stream"| Gateway
    Gateway --> Client
    Gateway -->|"Usage, account, and billing metadata"| Database
    Dashboard --> Firebase
    Dashboard -->|"Firebase-authenticated account requests"| Gateway
    Gateway --> Firebase
    Gateway --> Paddle
    Paddle -->|"Signed billing webhooks"| Gateway
```

### API integration

- `POST /v1/messages` accepts Anthropic Messages requests and uses the caller's Anthropic key from `x-provider-api-key`.
- `POST /v1/chat/completions` accepts the OpenAI Chat Completions format for OpenAI, Gemini, DeepSeek, and Groq, with the selected provider key in `x-provider-api-key`.
- Gemini also accepts Google's native `generateContent` and `streamGenerateContent` paths, including the Gemini Developer API and Vertex-style paths. These requests are translated into Relay's existing Gemini routing pipeline; the model in the URL is not a guarantee of the final routed model.
- Demo keys support caller-owned Anthropic requests and Gemini BYOK; other provider BYOK routes remain disabled for demo keys.
- `GET /v1/models?provider=...` discovers models available to the supplied provider key.

The native Google adapter currently supports text parts, system instructions, temperature, top-P, maximum output tokens, stop sequences, and one candidate. It does not support top-K, tools/function calls, multimodal parts, safety settings, or structured-response schemas. The Python `google-genai` SDK documents custom base URLs only for `enterprise=True`; that mode requires Google Cloud project/location configuration and Application Default Credentials. Gemini Developer API users without that setup can use the native HTTP endpoint or the OpenAI-compatible route.

The gateway key authenticates the Relay account. Provider keys are request-scoped: the gateway uses them for model discovery and provider requests, and does not save their raw values in its application database.

### Prompt processing

The gateway applies pattern-based secret masking and prompt cleanup, then sends the resulting text to Groq for refinement/analysis and a separate complexity-classification call. When Groq analysis is unavailable, optimizer budget configuration is invalid, or the monthly optimizer cap is reached, Relay continues with the original prompt and heuristic complexity routing. It records privacy-safe bypass metadata for the owner dashboard and sends `X-Gateway-Optimizer-Status: bypassed` and `X-Gateway-Notice` response headers. Eligible plain-text replies also include a notice; tool calls and structured-output replies are not modified. Database and billing-ledger failures remain explicit errors and are not treated as optimizer outages. Masking is partial, not comprehensive data-loss prevention.

## Data stored and sent

The application database stores account identifiers, Firebase account links, SHA-256 hashes of Relay keys, usage and billing records, wallet reservations and transactions, optimizer-budget aggregates, privacy-safe optimizer-bypass metadata (failure type, stage, status, key, and timestamp), and submitted dashboard feedback. Usage records include metadata such as model, complexity, token counts when reported, outcome, status, key, and timestamp. The gateway does not intentionally save API request or model response bodies in its usage, billing, or optimizer-bypass records. Free-text feedback is stored; users should not include secrets in feedback.

Prompts are processed by Groq and then sent to the selected final model provider. Pattern masking can miss sensitive material. Those providers handle submitted content under their own terms and settings; Relay cannot guarantee that third parties do not retain or otherwise process it. The application has no configured, documented automatic retention/deletion schedule for its account and usage records. Hosting and provider platforms may also retain their own operational logs.

Each HTTP response includes a generated `X-Request-ID`. Application request logs record that ID, method, status, and duration without request paths, headers, bodies, prompts, or model responses. Billing-provider failures are logged using status and a validated provider error code rather than free-text error details.

For billing, the gateway reserves funds before final-provider inference and settles against provider-reported token usage. A successful response without usable token counts leaves a `pending_usage` reservation; `/wallet` reports unresolved holds, but automatic reconciliation is not implemented.

## Hosting and current readiness limits

- The checked-in Render blueprint specifies a free web service, a default limit of 30 requests per minute per gateway key, and Paddle Sandbox. Actual live account settings can differ.
- The documented deployment uses Neon PostgreSQL and a Vercel-hosted Next.js dashboard; Firebase Authentication verifies dashboard users.
- Accounts are individual Firebase users. Organization membership, customer-facing SSO/SCIM, and company-wide team controls are not implemented.
- Startup uses SQLAlchemy `create_all`; the repository does not define a database migration system.
- The repository contains no load-test evidence establishing capacity for 170 engineers or hundreds of users. No independent security audit, certification, or production SLA is established by this architecture document.

Treat this as a truthful current-state map, not a production-readiness claim. Do not send confidential or regulated data, or promise a target capacity, without the required customer, provider, legal, security, and load-testing reviews.
