# Free deployment (Neon + Render)

## 1. Database (neon.com)
1. Create a project. In the connection dialog turn **connection pooling off** and copy the host, user and password.
2. In the SQL editor run `deploy/neon-readonly-role.sql` (set your own password), then `db/init/02-sample-data.sql`.

## 2. Groq
Create a free API key at console.groq.com.

## 3. Render (render.com)
New > Blueprint > pick this repo, then fill in:

| Variable | Value |
| --- | --- |
| `DATABASE_URL` | `postgresql+asyncpg://<owner>:<password>@<host>/<db>?ssl=require` |
| `TARGET_DATABASE_URL` | `postgresql+asyncpg://vigil_ro:<password>@<host>/<db>?ssl=require` |
| `GROQ_API_KEY` | your key |
| `SEED_ADMIN_EMAIL` / `SEED_ADMIN_PASSWORD` | your login (long password) |
| `CORS_ORIGINS` | the UI URL, for example `https://vigil-ui.onrender.com` (no trailing slash) |
| `VITE_API_URL` | the API URL, for example `https://vigil-api.onrender.com` (no trailing slash) |

Render may add a suffix to a service name. If the real URLs differ, correct the last two values and redeploy
both services (`VITE_API_URL` is baked in at build time).

## Limits
- The API sleeps after 15 idle minutes; the next request takes about a minute.
- Keep `SEED_DEMO_USERS=false` on a public URL: demo passwords are published, and anyone signed in can change
  them or make the server connect to a database host of their choosing.
- Behind Render's proxy the client IP comes from `X-Forwarded-For`, which a client can influence, so treat
  the login rate limit as best effort.
