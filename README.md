# Warehouse API

Django REST Framework backend for the warehouse management system. The React frontend lives in the UI repository, which holds the main README, `DESIGN.md` and `AI_USAGE.md`.

## Hosted demo

- API base URL: https://warehouse-api-wsnj.onrender.com
- Swagger UI: https://warehouse-api-wsnj.onrender.com/api/docs/
- Health check: https://warehouse-api-wsnj.onrender.com/health/
- UI that uses this API: https://warehouse-ui-five.vercel.app
- Demo usernames: `demo_admin`, `demo_auditor`, `demo_technician`. The passwords are given in the submission form.
- To inspect it, open Swagger, call `POST /api/auth/login/`, press Authorize and paste the token.
- The free tier sleeps when idle, so the first request can take up to a minute.

## Requirements

- Python 3.12 (developed and tested on 3.12.10)
- SQLite for local runs, PostgreSQL for the hosted demo

## Setup

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt

python manage.py migrate --noinput
python manage.py seed_demo
python manage.py runserver 127.0.0.1:8000 --noreload
```

On macOS or Linux, activate with `source .venv/bin/activate`.

`migrate` creates the schema and the 25 grid locations (A1 to E5, with A1 as the transfer point). `seed_demo` adds the demo accounts, the shuttle and sample pallet history. It can be run any number of times: it never duplicates data and never touches records it did not create.

## Environment variables

Copy `.env.example` to `.env` for local work. A `.env` file is ignored by git.

| Variable | Purpose | Default |
| --- | --- | --- |
| `SQLITE_PATH` | SQLite database file | `db.sqlite3` in the project root |
| `DATABASE_URL` | Postgres URL. When set, it replaces SQLite | unset |
| `DJANGO_SECRET_KEY` | Signing key. Set a real one when hosted | insecure dev key |
| `DJANGO_DEBUG` | `1` or `0` | `1` |
| `DJANGO_ALLOWED_HOSTS` | Comma separated hosts | `127.0.0.1,localhost` |
| `CORS_ALLOWED_ORIGINS` | Comma separated UI origins | `http://127.0.0.1:5173,http://localhost:5173` |
| `TOKEN_LIFETIME_HOURS` | Session length | `12` |
| `LOGIN_THROTTLE_RATE` | Login attempts per client | `60/min` |
| `EVAL_ADMIN_USERNAME` and `EVAL_ADMIN_PASSWORD` | Demo administrator | required by `seed_demo` |
| `EVAL_AUDITOR_USERNAME` and `EVAL_AUDITOR_PASSWORD` | Demo auditor | required by `seed_demo` |
| `EVAL_TECHNICIAN_USERNAME` and `EVAL_TECHNICIAN_PASSWORD` | Demo technician | required by `seed_demo` |

`seed_demo` creates or updates each account whose username and password are both set, and warns about the others. Passwords are never stored in the repository. Hosted usernames are `demo_admin`, `demo_auditor` and `demo_technician`.

## Tests

```powershell
python manage.py test
```

72 Django tests (all passing) cover login and session rules, the role permission matrix, load and unload validation and conflicts, user administration safeguards, the occupancy history, the seed command and the API documentation. The browser end-to-end suite (20 Playwright tests) lives in the UI repository.

## API documentation (Swagger)

With the server running:

| URL | What it is |
| --- | --- |
| `/api/docs/` | Swagger UI. Call `POST /api/auth/login/`, press **Authorize**, paste the token, then try any endpoint |
| `/api/redoc/` | The same documentation as a readable reference |
| `/api/schema/` | The OpenAPI 3 document, JSON with `?format=json` |

A snapshot is committed as `openapi.yaml`. Regenerate it after changing an endpoint:

```powershell
python manage.py spectacular --validate --fail-on-warn --file openapi.yaml
```

The documentation assets are served by the app, so the pages work offline. A test fails if an endpoint is added without being documented.

## API overview

All endpoints expect and return JSON. Authenticated calls send `Authorization: Token <token>`.

| Method and path | Who | Purpose |
| --- | --- | --- |
| `GET /health/` | anyone | Readiness check |
| `POST /api/auth/login/` | anyone | Returns a token and the user |
| `GET /api/auth/me/` | signed in | Current user |
| `POST /api/auth/logout/` | signed in | Ends this session only |
| `GET /api/warehouse/map/` | signed in | All 25 cells with pallets, plus occupied and free counts |
| `GET /api/warehouse/pallets/` | signed in | Pallets, filter with `status`, `search`, `ordering`, `page` |
| `GET /api/warehouse/pallets/<id>/` | signed in | One pallet with its load and unload history |
| `POST /api/warehouse/pallets/load/` | technician, admin | Load a pallet into a storage location |
| `POST /api/warehouse/locations/<label>/unload/` | technician, admin | Return the pallet at a location to A1 |
| `GET /api/shuttle/` | signed in | Shuttle identifier, status and battery |
| `GET /api/dashboard/` | auditor, admin | Current statistics, 7 day history, recent activity |
| `GET /api/warehouse/activity/` | auditor, admin | Every load and unload, newest first, paginated |
| `GET, POST /api/users/` | admin | List and create users |
| `PATCH, DELETE /api/users/<id>/` | admin | Change role or active state, remove access |
| `POST /api/users/<id>/reset-password/` | admin | Set a new password |

Errors use `{"detail": "..."}` for general problems and `{"field": "message"}` for validation. Status codes: 400 invalid input, 401 not signed in or session ended, 403 wrong role, 404 not found, 409 conflict with the current warehouse state.

## Key decisions

- **Sessions.** Tokens are random, stored only as a SHA-256 hash, expire after 12 hours and can exist several at once per user. Signing out, deactivating a user or resetting a password ends the affected sessions straight away.
- **Roles.** A `role` field on the user. Permission classes in `accounts/permissions.py` guard every view, so the rules hold without the UI.
- **Concurrency.** Occupancy rules are database constraints, not only code checks: one stored pallet per location, and unique pallet number and barcode among stored pallets. Load and unload run in a transaction with the location row locked, so two operators cannot take the same slot.
- **Unload keeps history.** An unloaded pallet is marked unloaded with a time and user. Its number and barcode can be reused later.
- **One source of truth.** Each pallet row records who loaded and unloaded it and when. The activity log, the daily history and the dashboard counts are all derived from those rows, so there is no separate movement or snapshot table that could disagree with them.
- **Occupancy history.** The value for a day is the number of occupied storage locations at the end of that day, rebuilt from each pallet's load and unload times. The last point is evaluated now, so it always equals the live count. Because it is derived from the pallet records there is no separate snapshot table that could drift.
- **Demo history.** `seed_demo` creates 20 pallets across the last 7 days, 10 of which are still stored. The daily values for the seed are 4, 6, 9, 8, 12, 11 and 10. The timestamps are relative to the day you run the seed, so the shape is the same on any day.
- **Removing users.** Deactivation, not deletion, so audit records keep their operator. An administrator cannot demote or deactivate themselves, and the last active administrator cannot be removed.
- **Time.** Everything is stored and grouped in UTC.

## Local versus hosted

- Local runs use SQLite. The hosted demo uses PostgreSQL through `DATABASE_URL`, with `DJANGO_DEBUG=0`, a real secret key and the hosted UI origin in `CORS_ALLOWED_ORIGINS`.
- SQLite ignores row locks. The constraints above still prevent double booking, and the second request receives a 409.
- Free hosting sleeps when idle, so the first request after a pause can take up to a minute.
