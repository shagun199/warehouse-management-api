# Warehouse Management System — API

Django REST Framework backend for the 5×5 automated shuttle Warehouse Management System.

## Supported Runtime

- **Python**: `3.12` (tested on CPython `3.12.16`)
- **Framework**: Django `5.2` + Django REST Framework `3.16` + SimpleJWT

## Local Setup

1. Create and activate a virtual environment:

   ```bash
   python -m venv .venv
   # Windows PowerShell:
   .\.venv\Scripts\Activate.ps1
   # Linux / macOS:
   source .venv/bin/activate
   ```

2. Install dependencies:

   ```bash
   pip install -r requirements.txt
   ```

3. Configure environment variables (see `.env.example`). At minimum, supply demo account credentials before seeding:

   - `EVAL_ADMIN_USERNAME` / `EVAL_ADMIN_PASSWORD`
   - `EVAL_AUDITOR_USERNAME` / `EVAL_AUDITOR_PASSWORD`
   - `EVAL_TECHNICIAN_USERNAME` / `EVAL_TECHNICIAN_PASSWORD`

   Optional local database path override:

   - `SQLITE_PATH=/path/to/eval.sqlite3`

4. Run database migrations and idempotent seeding:

   ```bash
   python manage.py migrate --noinput
   python manage.py seed_demo
   ```

5. Start the API server:

   ```bash
   python manage.py runserver 127.0.0.1:8000 --noreload
   ```

6. Run automated tests:

   ```bash
   python manage.py test
   ```

## Local vs. Hosted Operation

- **Local evaluation** uses SQLite (`SQLITE_PATH` takes precedence when set, otherwise `db.sqlite3` in the repository root).
- **Hosted deployment** leaves `SQLITE_PATH` unset and supplies a persistent PostgreSQL `DATABASE_URL` (e.g., Render / Neon / Supabase) alongside `DJANGO_DEBUG=False`, `DJANGO_SECRET_KEY`, `DJANGO_ALLOWED_HOSTS`, and `CORS_ALLOWED_ORIGINS`. Static admin assets are served via WhiteNoise and the app runs behind Gunicorn (`Procfile`).

## API Endpoints

| Method | Path | Access | Purpose |
| --- | --- | --- | --- |
| `GET` | `/api/health/` (and `/`) | Public | Unauthenticated readiness probe |
| `POST` | `/api/auth/login/` | Public | Obtain JWT access/refresh tokens + user role |
| `POST` | `/api/auth/refresh/` | Public (refresh token) | Refresh access token |
| `GET` | `/api/auth/me/` | Authenticated | Current user profile and role |
| `GET` | `/api/warehouse/` | Authenticated | Full 5×5 floor grid, occupancy summary, and shuttle snapshot |
| `POST` | `/api/warehouse/load/` | Technician, Admin | Load a pallet via A1 to a free storage location |
| `POST` | `/api/warehouse/unload/` | Technician, Admin | Unload a pallet from storage via A1 |
| `GET` | `/api/shuttle/` | Authenticated | Read-only database-backed shuttle status |
| `GET` | `/api/auditor/dashboard/` | Auditor, Admin | Live capacity summary, 7-day history, active pallets, recent movements |
| `GET`, `POST` | `/api/users/` | Admin | List or create users |
| `PATCH`, `DELETE` | `/api/users/<id>/` | Admin | Update role/active status or remove user access |
| `POST` | `/api/users/<id>/reset-password/` | Admin | Reset user password and invalidate prior tokens |

## Evaluation Automation

`evaluation.json` configures `DJANGO_ALLOWED_HOSTS`, `CORS_ALLOWED_ORIGINS`, `python manage.py seed_demo`, and readiness path `/api/health/`. Repeating `seed_demo` updates the configured `EVAL_*` demo accounts idempotently without duplicating accounts or overwriting existing inventory/history.
