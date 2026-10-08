# Relay Gateway Dashboard

## Local development

Run the FastAPI gateway from the project root, then start Next.js:

```powershell
Set-Location .\frontend
npm run dev
```

Open http://localhost:3000. The dashboard connects to `http://127.0.0.1:8000`
by default. Set `NEXT_PUBLIC_GATEWAY_API_URL` in `frontend/.env.local` to use a
different gateway URL. On the backend, add the dashboard origin to
`FRONTEND_ORIGINS` if it differs from the default localhost origins.

Enter a gateway API key in the dashboard to load analytics scoped to that key.
The key is kept in page memory only and is cleared when you disconnect or reload
the page. Do not commit `.env.local` or share the key.

## What analytics mean

The dashboard reads persisted events from the gateway's authenticated
`GET /analytics?days=7|30|90` endpoint. The backend records request outcomes,
selected models, complexity tier, and provider-reported token counts. Token
totals use measured counts from analyzer/refinement and completion calls when
available. Requests with incomplete provider usage are reported separately
and excluded from token sums.

Token savings and dollar savings are intentionally not displayed: there is no
measured unoptimized baseline or complete provider pricing ledger to calculate
them accurately. Existing traffic from before usage-event recording was added
is not backfilled; new requests appear after the gateway restarts with the
updated code.

## Deployment

See the repository-root [deployment guide](../DEPLOYMENT.md) for the Render,
Neon, and Vercel setup. Set `NEXT_PUBLIC_GATEWAY_API_URL` to the deployed
gateway URL in Vercel, and configure the deployed dashboard origin in the
backend's `FRONTEND_ORIGINS`.
