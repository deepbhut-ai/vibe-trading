# Vibe-Trading FastAPI Gateway

A FastAPI front-door in front of the [Vibe-Trading](https://github.com/HKUDS/Vibe-Trading) agent server. It adds:

- **JWT authentication** (access + refresh tokens, OAuth2 password flow)
- **User management** (register / login / update / delete, superuser-only listing)
- **AI routes** that proxy natural-language prompts to the upstream `vibe-trading serve` server
- **MySQL** storage via SQLAlchemy 2.x

## Project structure

```
fastapi/
├── app/
│   ├── main.py            # FastAPI app factory + lifespan
│   ├── config.py          # pydantic-settings (reads .env)
│   ├── database.py        # SQLAlchemy engine, session, Base
│   ├── security.py        # bcrypt hashing + JWT encode/decode
│   ├── routers/
│   │   ├── auth.py        # /auth/register /login /refresh /me
│   │   ├── users.py       # /users/me + admin-only list/get
│   │   └── ai.py          # /ai/health /ai/run /ai/run/stream
│   ├── models/            # SQLAlchemy ORM models
│   ├── schemas/           # Pydantic request/response schemas
│   ├── services/          # business logic + vibe-trading HTTP client
│   └── utils/             # shared FastAPI dependencies
├── tests/                 # pytest + TestClient (in-memory SQLite)
├── .env
├── requirements.txt
└── README.md
```

## Prerequisites

1. **Python 3.11+**
2. **MySQL** running and reachable (e.g. `localhost:3306`)
3. **Vibe-Trading server** running (the upstream this gateway proxies to):
   ```bash
   # from the parent vibe-trading project
   .venv/bin/vibe-trading serve --port 8899
   ```

## Setup

```bash
cd fastapi
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

Create the MySQL database:

```sql
CREATE DATABASE vibe_trading_gateway CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
```

Edit `.env`:

- `SECRET_KEY` — generate with `openssl rand -hex 32`
- `DATABASE_URL` — your MySQL connection string
- `VIBE_TRADING_BASE_URL` — the vibe-trading server URL (default `http://localhost:8899`)
- `VIBE_TRADING_API_KEY` — set only if the upstream requires a bearer token

## Run

```bash
uvicorn app.main:app --reload --port 8000
```

Open the interactive docs: <http://localhost:8000/api/v1/docs>

## API overview

All routes are prefixed with `/api/v1`.

| Method | Path | Auth | Description |
|--------|------|------|-------------|
| POST | `/auth/register` | — | Create a new user |
| POST | `/auth/login` | — | OAuth2 password flow → JWT tokens |
| POST | `/auth/refresh` | — | Exchange a refresh token for new tokens |
| GET | `/auth/me` | user | Current user profile |
| GET | `/users/me` | user | Current user |
| PATCH | `/users/me` | user | Update current user |
| DELETE | `/users/me` | user | Delete current user |
| GET | `/users` | superuser | List all users |
| GET | `/users/{id}` | superuser | Get a user by id |
| GET | `/ai/health` | user | Upstream vibe-trading health |
| POST | `/ai/run` | user | One-shot agent prompt → JSON answer |
| POST | `/ai/run/stream` | user | One-shot agent prompt → SSE stream |
| GET | `/ai/sessions` | user | List upstream sessions |
| POST | `/ai/sessions` | user | Create an upstream session |
| GET | `/ai/sessions/{id}` | user | Get an upstream session |
| DELETE | `/ai/sessions/{id}` | user | Delete an upstream session |
| POST | `/ai/sessions/{id}/messages` | user | Send a prompt to a session |
| GET | `/ai/sessions/{id}/messages` | user | List messages (read the final answer) |
| GET | `/ai/sessions/{id}/events` | user | SSE stream for a session |
| POST | `/ai/sessions/{id}/cancel` | user | Cancel an in-flight run |

## Example: register → login → ask the agent

```bash
# 1. Register
curl -X POST http://localhost:8000/api/v1/auth/register \
  -H "Content-Type: application/json" \
  -d '{"email":"alice@example.com","username":"alice","password":"supersecret"}'

# 2. Login (form-encoded, OAuth2 password flow)
TOKEN=$(curl -s -X POST http://localhost:8000/api/v1/auth/login \
  -d "username=alice@example.com&password=supersecret" | python -c "import sys,json;print(json.load(sys.stdin)['access_token'])")

# 3. Run an agent prompt
curl -X POST http://localhost:8000/api/v1/ai/run \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"prompt":"Backtest a 20/50 MA crossover on AAPL for the past year"}'
```

## Tests

```bash
pytest -v
```

Tests use an in-memory SQLite database (overriding MySQL) so they run without a live MySQL or vibe-trading server. The AI route tests mock the upstream client.

## Notes

- Tables are auto-created on startup when `DEBUG=true` (via `Base.metadata.create_all`). For production, use **Alembic** migrations.
- The `/ai/*` routes proxy to the vibe-trading server's `/run` and `/run/stream` endpoints. Adjust the paths in `app/services/vibe_trading_client.py` if your upstream exposes different routes.
- Passwords are hashed with bcrypt; JWTs are signed with HS256.