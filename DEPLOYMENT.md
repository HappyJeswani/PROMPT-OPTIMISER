# Free deployment guide

This project is prepared for a Render FastAPI service, Neon PostgreSQL
database, and Vercel Next.js frontend. Deployments and free-tier availability
are subject to each provider's terms, quotas, and account eligibility.

See [ARCHITECTURE.md](./ARCHITECTURE.md) for the current request/data flow and
known readiness limits. The gateway's usage and billing tables store
accounting metadata rather than request or model-response bodies, but prompts
are processed by Groq and sent to the selected model provider. Pattern-based
masking is not comprehensive, provider retention is governed by each provider's
terms/settings, and dashboard feedback text is stored. Do not describe the
service as storing no data or promise confidential-data handling without a
separate retention and provider review.

Responses include a generated `X-Request-ID`; application request logs record
the ID, method, status, and duration without logging request paths or content.
Billing-provider errors are logged with a validated error code rather than
free-text provider details.

## Before deploying

- Create a GitHub repository and push this project. Do not add `.env`,
  `gateway.db`, virtual environments, or API keys to Git.
- Create accounts with Render, Neon, and Vercel.
- Have the Groq API key available for the Render environment settings. Do not
  set it as a `NEXT_PUBLIC_` variable or paste it into source code.

## Deploy the backend

1. In Neon, create a PostgreSQL project and copy its connection string. Keep it
   private.
2. In Render, choose **New > Blueprint** and connect the GitHub repository.
   Render will read `render.yaml` and prepare the `relay-gateway` web service.
3. Set the service's `DATABASE_URL` to the Neon connection string and
   `GROQ_API_KEY` to the server-side Groq key. Keep `APP_ENV=production`.
   Configure `GROQ_OPTIMIZER_MONTHLY_BUDGET_USD` and the optimizer model's
   current input/output prices using the variable names in `.env.example`.
   Without valid optimizer budget settings, Relay continues with the original
   prompt and heuristic complexity routing; the owner dashboard records the
   bypass. Keep these values configured to enable optimization and its budget
   guard.
   Render's free web service sleeps after inactivity and its local filesystem
   is temporary; the app requires the configured PostgreSQL database and fails
   startup rather than silently using temporary SQLite in production.
4. Deploy and check `https://<render-service>.onrender.com/`. It should return
   JSON with `"status": "online"`. The first request after an idle period may
   take about a minute while the free service wakes.

## Create a gateway key in the hosted database

The existing local SQLite users and keys are not copied to Neon. Create a new
deployment key:

1. Put the Neon connection string in the ignored root `.env` file as
   `DATABASE_URL=...` (do not commit or share this file).
2. Run `.\venv\Scripts\python.exe .\seed.py` from the project root.
3. Save the one-time `gw-...` key printed by the script in a password manager.
   The database stores only its hash. Do not send the key in chat or store it
   in the frontend source.
4. Remove `DATABASE_URL` from `.env` if you do not want local scripts to keep
   targeting the hosted database.

## Deploy the frontend

1. In Vercel, import the same GitHub repository and set the project root
   directory to `frontend`.
2. Add the environment variable
   `NEXT_PUBLIC_GATEWAY_API_URL=https://<render-service>.onrender.com` for the
   Production environment, then deploy.
3. Copy the Vercel production origin (for example,
   `https://your-dashboard.vercel.app`, without a trailing slash). Set the
   Render `FRONTEND_ORIGINS` variable to that exact origin and redeploy the
   backend. Add additional comma-separated origins only when needed.
4. In Vercel, configure `NEXT_PUBLIC_FIREBASE_API_KEY`,
   `NEXT_PUBLIC_FIREBASE_AUTH_DOMAIN`, `NEXT_PUBLIC_FIREBASE_PROJECT_ID`, and
   `NEXT_PUBLIC_FIREBASE_APP_ID` for Production. For Paddle Sandbox also add
   `NEXT_PUBLIC_PADDLE_ENVIRONMENT=sandbox` and
   `NEXT_PUBLIC_PADDLE_CLIENT_TOKEN` using the Sandbox client-side token from
   Paddle. These are frontend configuration values; the client-side token is
   designed to be public and should be restricted to your approved website
   domain in Paddle. Then redeploy. Firebase values
   identify the Firebase web app; the separate Firebase service-account JSON
   stays server-side in Render.
5. Open the site root to view the public landing page, select **Create
   account**, and verify the email before signing in. The dashboard requires a
   Firebase-authenticated account; create a gateway key from **API keys**.
   The **Analytics** page shows requests made through keys owned by that
   account. Local users, keys, and analytics are not migrated.
6. **Billing** shows wallet balances and top-up history. Sandbox checkout is
   available only after the four Paddle variables below are configured on
   Render and the webhook is subscribed. Test checkout and webhook crediting
   with a sandbox transaction before using customer funds.
7. **Feedback** accepts authenticated bug reports, ideas, and billing
   questions. Confirm that the deployed backend's CORS origin and Firebase
   authorized domain both exactly match the Vercel production domain.

## Important free-tier limits

Free hosting is suitable for a prototype, not a reliability or production
guarantee. Render free web services sleep when idle and have ephemeral local
storage, so PostgreSQL is required. Neon Free has usage/storage limits and
scales to zero after inactivity. Vercel Hobby is intended for personal
projects and has usage limits. Provider quotas and policies can change; check
the provider dashboards before exposing the service to users.

The gateway now has a separate prepaid USD wallet and append-only usage debit
ledger; it does not repurpose the legacy `token_balance` field. Requests reserve
funds before final-provider inference, clamp generated output to 8,192 tokens,
settle against final-provider-reported token usage after a successful response,
and release reservations after upstream failures. Groq prompt-optimizer usage
remains an operator expense and is not charged to the wallet. If a successful
provider response omits usage, the reservation remains held for reconciliation
instead of silently charging an estimate. Non-streaming responses expose
`X-Gateway-Billing-Status` (`charged`, `pending-usage-reconciliation`, or
`not-charged`); streaming responses identify that settlement completes when the
stream ends. `GET /wallet` reports balances, reserved funds, and unresolved
usage-count holds.

Gateway prices default to $0.50 per million final-provider input tokens and
$1.00 per million final-provider output tokens. Firebase Authentication now
supports verified email/password and Google sign-in when enabled and configured.
The backend verifies Firebase ID tokens and verified email claims before linking
an account to its API keys. Authenticated users can create up to 10 active keys
and revoke their own keys; plaintext key material is shown only at creation.
Account-scoped analytics and wallet endpoints aggregate only keys owned by the
signed-in Firebase account. Keys are free to create; new accounts can have 10
active keys and those keys cannot make billable requests until the account has
prepaid credit. Wallet balance and reservations are shared across the owner's
keys. The account-wide wallet is created lazily; on first use, existing per-key
wallet balances and reservations are consolidated into it, preserving the
existing funded balance. The old per-key wallet rows are retained as migration
history and are no longer used for new charges.

Paddle purchases can optionally unlock a one-time enterprise tier: $100 adds
$100 shared prepaid credit and permanently permits up to 200 active keys; $500
adds $500 and permanently permits up to 1,000. The entitlement is applied only
after the signed completion webhook matches the locally recorded plan purchase.
Both custom wallet credit and the enterprise purchases stop working once the
account's available prepaid balance is exhausted; automatic overage invoicing
is not enabled.

The Paddle sandbox top-up integration uses server-created transactions and
credits the shared account wallet only after a
signature-verified `transaction.completed` webhook. The transaction is matched
to the locally recorded user, key, amount, USD currency, configured one-dollar
credit price, and Paddle's pre-tax subtotal with no discount; applicable taxes
remain separate from wallet credit. Duplicate completion events cannot credit
twice.
If a completion webhook arrives before the local pending-checkout record is
committed, the endpoint returns a retryable `503` instead of acknowledging and
discarding a paid transaction.
Top-ups are whole-dollar amounts from $5 through $500. Revoke is blocked while
a key has unresolved usage or a pending top-up; account-wide funds are not
destroyed when an individual key is revoked.
Refund/chargeback handling and live Paddle payments must be verified before
launching paid access.

To configure sandbox checkout on Render, set `PADDLE_ENVIRONMENT=sandbox`,
`PADDLE_API_KEY` to a sandbox API key, `PADDLE_CREDIT_PRICE_ID` to a one-time
USD price of $1.00 per unit, and `PADDLE_WEBHOOK_SECRET` to the secret for a
Paddle notification destination subscribed to `transaction.completed` at
`https://<render-service>.onrender.com/webhooks/paddle`. The customer selects
an integer quantity from 5 to 500; each unit is one dollar of gateway wallet
credit. Paddle may collect applicable taxes in addition to that credit amount.
Keep all API and webhook secrets only in Render. `GET /account/billing` reports
the account's top-up history; `POST /account/billing/checkout` creates a
customer-owned checkout. Only the signed Paddle webhook can add a wallet
credit.

The frontend routes are `/` (public landing page), `/login` (email/password
and Google sign-in/sign-up), `/dashboard` (usage overview), and
`/dashboard/keys`, `/dashboard/billing`, `/dashboard/analytics`, and
`/dashboard/feedback` (authenticated account pages). Set the Paddle Sandbox
default payment link to `https://<your-vercel-domain>/pay`; that route loads
Paddle.js, initializes it using the public Sandbox client-side token, and opens
the transaction referenced by Paddle's `_ptxn` query parameter. A signed-out
visitor to an account page is redirected to `/login`. The public landing and account UI
are customer-facing, but the site still needs operator-provided business
identity, support contact, and reviewed privacy, terms, refund, and dispute
policies before being presented as a production-ready paid service. Do not
publish invented or placeholder legal details.

Do not enable live checkout or expose paid usage to customers until Paddle
approves the business, live credentials and webhook are configured, refunds
and disputes have an operator process, and deployed end-to-end payment and
wallet reconciliation tests have passed.

To enable account sign-in, create a Firebase project and web app; enable Email /
Password and Google in Firebase Authentication; configure the Vercel frontend
with `NEXT_PUBLIC_FIREBASE_API_KEY`, `NEXT_PUBLIC_FIREBASE_AUTH_DOMAIN`,
`NEXT_PUBLIC_FIREBASE_PROJECT_ID`, and `NEXT_PUBLIC_FIREBASE_APP_ID`; and set
the backend-only `FIREBASE_SERVICE_ACCOUNT_JSON` secret on Render. Add the
deployed Vercel domain to Firebase's authorized domains and configure the
Google OAuth consent/supported domains in the Firebase project. Never place
the service-account JSON in the frontend environment or source control. The
local `.env.example` lists the variable names.

`Base.metadata.create_all()` creates new wallet and Firebase-link tables on
startup; it does not migrate or alter existing tables. Review the production
database backup and schema-creation process before deployment. The wallet
ledger stores integer USD nanos to avoid floating-point balance arithmetic.

Authenticated endpoints are limited to 30 requests per gateway key per UTC
minute by default (`RATE_LIMIT_REQUESTS_PER_MINUTE`). The counter is stored in
PostgreSQL/SQLite and updated atomically, and excess requests receive HTTP 429
with `Retry-After`. This is a basic fixed-window abuse safeguard, not a billing
limit: clients may make a burst up to the full allowance on either side of a
minute boundary. Tune the cap for a pilot and add monitoring before opening
access. `token_balance` is still not decremented and must not be represented as
customer credits. New customer keys are created with `token_balance=0` and use
the separate USD wallet.

Prompt processing currently sends the user's prompt to the configured Groq
optimizer. Refinement/intent analysis and the subsequent complexity
classification are separate Groq API calls; the second call receives the
already-refined prompt so model-tier selection follows refinement. Configure
multiple server-side keys in Render's `GROQ_API_KEYS` secret as a
comma- or newline-separated list. Calls are distributed round-robin within
each backend process; the legacy `GROQ_API_KEY` is still supported and is
included unless it duplicates a key in the pool. Model catalogs are cached
separately per key. This distributes traffic but does not increase any key's
provider quota, retry requests rejected by Groq, or guarantee capacity across
workers. Monitor provider limits and configure every key in the pool with
the same required model access. Disclose third-party processing and review
applicable provider terms before sending client data or selling access.

The optimizer has a global monthly USD budget shared across gateway keys and
workers. Before sending either optimizer call, the gateway reserves the
worst-case estimated cost using UTF-8 input-size ceilings, bounded model
outputs, and the configured per-million-token prices. After a successful
analysis, it replaces the reservation with Groq-reported input/output token
usage; when usage is unavailable, it conservatively retains the full
reservation as spent. Reservations and spend are stored in the configured
database. If the remaining monthly budget is insufficient, the request is
forwarded with the original prompt and heuristic complexity routing. No Groq
optimizer call is made when the cap prevents a reservation. Bypasses are
recorded without prompt text and surfaced in the owner dashboard and response
headers. A database failure while reserving or settling the budget is still an
explicit error and is not treated as an optimizer outage.

Set all three optimizer budget variables for `GROQ_OPTIMIZER_MODEL`; the
budget value is in USD and prices are USD per million input/output tokens.
The `openai/gpt-oss-20b` and `openai/gpt-oss-120b` models use Groq strict
JSON-schema output for optimizer responses. Other configured models use JSON
object mode and are validated by the gateway; if analysis cannot be validated,
the request continues with the original prompt and heuristic complexity
routing. Eligible plain-text replies include a notice; tool and structured
outputs remain unchanged. Clients can inspect `X-Gateway-Optimizer-Status` and
`X-Gateway-Notice`.
The `.env.example` price values (`$0.075` input and `$0.30` output per million
tokens) were transcribed from the Groq console screenshot shared on
2026-10-09 for `openai/gpt-oss-20b`. Confirm those rates in the account before
using them; they are not fetched or verified dynamically. The optimizer caps
its generated output at 2,048 tokens for refinement and 256 tokens for
classification. This is an application
side estimate, not a provider-enforced billing limit: incorrect/stale prices,
provider-side accounting differences, or taxes can make the Groq invoice
differ. Re-check the configured prices when changing the optimizer model or
when Groq changes pricing. Reservations that cannot be reconciled remain
charged for that month, favoring a conservative cap over accidentally
under-counting a failed upstream call.

## Measuring routing quality and cost

`evals/model_routing_cases.json` contains a small, provider-neutral starter set
with low/medium/high expected tiers and answer-review criteria. Run
`python -m evals.run_model_routing_eval --help` for options. Live requests
require an explicit `--live` flag plus `GATEWAY_EVAL_URL`,
`GATEWAY_EVAL_API_KEY`, and `GATEWAY_EVAL_PROVIDER_API_KEY` in the local
environment or ignored root `.env` file (the variable names are listed in
`.env.example`). Do not put credentials in command-line arguments or the
report.

For example, after setting those variables securely, run
`python -m evals.run_model_routing_eval --live --provider anthropic --paired-claude --limit 3`.
The runner executes three cases by default (the explicit `--limit 3` is shown
for clarity). For each case, it calls the gateway, then calls Anthropic
directly with the original prompt and the exact model selected by the gateway.
Both calls can incur provider charges; the gateway call also incurs Groq
optimizer cost. Review the prompts before running. The runner supports
`anthropic`, `openai`, `gemini`, `deepseek`, and `groq`; Anthropic uses the
gateway's `/v1/messages` protocol and the other providers use
`/v1/chat/completions`. Paired before/after comparison is currently available
for Anthropic only.

The local `evals/routing-evaluation.json` report records selected model,
latency, reported token usage, answer text, and the review criteria; it is
ignored by Git. Optional model prices can be supplied as a JSON file keyed by
exact model ID, with `input_usd_per_million_tokens` and
`output_usd_per_million_tokens` values, to estimate per-answer cost. Estimates
cover only the final provider and are not provider invoices. Optimizer usage
is returned in `X-Gateway-Optimizer-Input-Tokens` and
`X-Gateway-Optimizer-Output-Tokens` response headers. Include the exact
`GROQ_OPTIMIZER_MODEL` price in the same file to estimate optimizer cost. The
paired comparison reports raw input-token reduction and gross Claude API cost
change including output tokens.
`GATEWAY_PRICE_INPUT_USD_PER_MILLION_TOKENS` and
`GATEWAY_PRICE_OUTPUT_USD_PER_MILLION_TOKENS` default to the proposed service
rates of $0.50/M input and $1.00/M output. The evaluator estimates the gateway
service fee on optimized final-provider usage, then reports client net savings
as gross Claude API savings minus that service fee. It separately reports
estimated optimizer cost and operator margin before hosting, payment
processing, tax, and other costs. Evaluator outputs are pricing estimates and
do not prove savings or answer quality. Production wallet charges use actual
final-provider-reported usage, not the evaluator's model-price estimates. The
service fee can exceed client savings, so do not represent a run as savings
unless the answers are comparably useful and measured net savings are positive.
Quality scores for both answers are left blank for human review. Expand the
cases with representative, non-sensitive workloads before changing routing
policy.

If the selected Claude model is not known before the first comparison, run
without `--prices`, then create a local price JSON keyed by the exact model ID
returned in the report and run
`python -m evals.run_model_routing_eval --reprice-report evals/routing-evaluation.json --prices evals/claude-api-prices.json`.
This writes `evals/routing-evaluation-priced.json` without making any provider
calls. Add the screenshot-confirmed Groq optimizer model price to that same
file to include optimizer cost in the summary.

## Claude CLI BYOK model routing (initial provider adapter)

The authenticated `GET /v1/models?provider=<provider>` endpoint discovers live
catalog entries for `anthropic`, `gemini`, `openai`, `deepseek`, and `groq`.
Supply the gateway key in `x-api-key` or a Bearer token, plus the customer's
provider key in `x-provider-api-key`. The model list is cached for five
minutes using only a SHA-256 digest of the provider key as the cache key; the
raw key is not persisted. Gemini entries are filtered to models that advertise
`generateContent`.

Catalog discovery proves only that a provider listed a model for that
credential at the time of the check. It does not guarantee generation access,
capacity, or that a model will remain available after the response.

The gateway supports Anthropic Messages requests on `POST /v1/messages` when
both headers are sent:

- `x-api-key` or `Authorization: Bearer ...`: the gateway key.
- `x-provider: anthropic` and `x-provider-api-key`: the customer's Anthropic
  key. It is forwarded only to Anthropic and is not stored in the database.

By default, the gateway classifies current Anthropic catalog entries named
Haiku, Sonnet, and Opus as low, medium, and high respectively, and chooses
only a matching entry returned for that customer's key. If a desired family
is absent, it falls back to another recognized, available tier. Optional
`ANTHROPIC_MODEL_LOW`, `ANTHROPIC_MODEL_MEDIUM`, and
`ANTHROPIC_MODEL_HIGH` values override family selection only if those IDs are
present in the customer's live catalog. Unknown Claude families are not
guessed.

Claude Code supports `ANTHROPIC_BASE_URL` and
`ANTHROPIC_CUSTOM_HEADERS`; custom headers require Claude Code v2.1.227 or
later. Configure the gateway key as `ANTHROPIC_AUTH_TOKEN`, leave
`ANTHROPIC_API_KEY` unset, and set the two custom headers above. This routes
Claude Code through the gateway while keeping its gateway authentication
separate from the customer's Anthropic key.
Anthropic tool-use continuations are forwarded with their `tool_result` blocks
intact; when a continuation has no ordinary user text, the gateway analyzes the
most recent preceding text from the conversation. Text inside tool results is
also checked by the secret masker.

Gemini, OpenAI, DeepSeek, and Groq customer-key generation routing is
available on `POST /v1/chat/completions`, which accepts the OpenAI Chat
Completions protocol and uses the customer's `x-provider-api-key`. The supported
providers are `gemini`, `openai`, `deepseek`, and `groq`. Model selection is
based on the refined prompt's complexity and only on a model ID present in the
live key-scoped catalog. Set optional provider tier overrides in the Render
environment when an ID cannot be reliably classified by its public family
name; an override is ignored unless that model is present in the live catalog.

Example request (use a secret manager or local secure input for real keys):

```powershell
$headers = @{
    Authorization = "Bearer <GATEWAY_KEY>"
    "x-provider" = "gemini"
    "x-provider-api-key" = "<CUSTOMER_GEMINI_KEY>"
}
$body = @{
    model = "ignored-client-model"
    messages = @(@{ role = "user"; content = "Summarize this paragraph." })
} | ConvertTo-Json -Depth 8
Invoke-RestMethod `
    -Uri "https://<gateway-host>/v1/chat/completions" `
    -Method Post `
    -Headers $headers `
    -ContentType "application/json" `
    -Body $body
```

The client-supplied `model` is deliberately replaced by the router's live,
key-accessible selection. The provider key is request-scoped and must never be
put in browser code, saved to logs, or included in a support screenshot.

These are text/chat-completions adapters, not a guarantee of identical support
for every provider-specific feature. Tool/function calls, images, JSON modes,
and streaming behavior depend on each provider's OpenAI-compatible API support
and should be validated with that provider before relying on them. Claude Code
uses `/v1/messages`; cross-provider translation of its full Anthropic protocol
to Gemini/OpenAI/DeepSeek is not implemented.

## Google Gen AI native API and SDK

The gateway also accepts the native Google request protocol:

- Gemini Developer API: `POST /v1beta/models/{model}:generateContent` and
  `POST /v1beta/models/{model}:streamGenerateContent` (the stable `/v1` paths
  are also available).
- Vertex-style SDK paths:
  `POST /v1/projects/{project}/locations/{location}/publishers/google/models/{model}:generateContent`
  and the matching `:streamGenerateContent` path. The `/v1beta1` Vertex-style
  paths are also available.

Authenticate with the Relay key in `x-api-key` (or a Bearer token). Supply the
customer's Gemini API key in `x-provider-api-key` or `x-goog-api-key`. If both
provider-key headers are present, they must match. The model in the URL is
accepted for SDK compatibility; Relay still selects a key-accessible model
using its prompt-complexity router.

This adapter currently supports text parts, `systemInstruction`, and
`generationConfig` fields `temperature`, `topP`, `maxOutputTokens`,
`stopSequences`, and `candidateCount: 1`. It translates Google response and
streaming shapes to the native Google response format. `topK`, tools/function
calls, images or other multimodal parts, safety settings, and structured
response schemas are rejected rather than silently ignored.

Google's Python `google-genai` documentation currently limits custom base URLs
to `enterprise=True`. That SDK mode requires Google Cloud project/location
configuration and Application Default Credentials; the Gemini API key is still
passed separately to Relay as `x-provider-api-key`:

```python
import os
from google import genai
from google.genai import types

client = genai.Client(
    enterprise=True,
    project=os.environ["GOOGLE_CLOUD_PROJECT"],
    location=os.environ["GOOGLE_CLOUD_LOCATION"],
    http_options=types.HttpOptions(
        base_url="https://<gateway-host>",
        headers={
            "x-api-key": os.environ["RELAY_API_KEY"],
            "x-provider-api-key": os.environ["GEMINI_API_KEY"],
        },
    ),
)
response = client.models.generate_content(
    model="gemini-2.5-flash",
    contents="Explain what an AI gateway does in two sentences.",
)
print(response.text)
```

For a Gemini Developer API account without Google Cloud ADC, use the native
HTTP endpoint or the existing OpenAI-compatible route; the Python SDK's
API-key-only setup does not document custom gateway base URLs.

The low/medium/high assignment uses provider naming conventions or explicit
operator overrides, not a centrally verified price/quality ranking. It does
not yet prove that a selected tier is the cheapest model that meets a quality
target. Build a measured prompt benchmark and pricing table before making that
claim.

## Owner console

Set `OWNER_EMAILS` (comma-separated, verified Firebase emails) on the backend host, then sign in at `/owner-login`. Leave it empty to disable owner access. New tables are created automatically at startup; no migration is needed.

The owner console can issue up to 10 active pitch/demo keys at a time. Each
expires after 30 days, is rate-limited to 20 requests per minute, and has a
maximum $5 allowance measured at the configured Relay usage rates. Demo requests
do not debit a Relay wallet. Demo keys support Anthropic BYOK on `/v1/messages`
and Gemini BYOK through Google's native routes or `/v1/chat/completions` with
`x-provider: gemini`; other provider routes remain unavailable to demo keys.
Callers must provide their own provider API key and are billed directly by that
provider. The allowance is not a cap on that separate provider bill. Prompt
optimization still uses the service's shared, configured monthly optimizer
budget. Demo keys are shown only once, can be revoked by the owner, and are
stored as hashes.
