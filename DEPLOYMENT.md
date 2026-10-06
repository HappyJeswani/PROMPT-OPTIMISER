# Free deployment guide

This project is prepared for a Render FastAPI service, Neon PostgreSQL
database, and Vercel Next.js frontend. Deployments and free-tier availability
are subject to each provider's terms, quotas, and account eligibility.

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
4. Open the Vercel site, connect the deployment key, and send a small test
   request through the gateway. New events will appear in that deployment's
   analytics; local analytics are not migrated.

## Important free-tier limits

Free hosting is suitable for a prototype, not a reliability or production
guarantee. Render free web services sleep when idle and have ephemeral local
storage, so PostgreSQL is required. Neon Free has usage/storage limits and
scales to zero after inactivity. Vercel Hobby is intended for personal
projects and has usage limits. Provider quotas and policies can change; check
the provider dashboards before exposing the service to users.

This deployment does not add user registration, billing, paid key limits,
rate limiting, or administrator controls. The dashboard currently requires a
gateway key, and requests continue to depend on the configured Groq account.
The `token_balance` field currently is not checked or decremented by gateway
requests. Treat this deployment as a private prototype: do not distribute
gateway keys or invite public traffic until usage limits and rate limiting are
implemented.
