# RepoMind AI — V1 Backend Deployment Notes

This document summarizes the minimum configuration required to deploy RepoMind AI V1 safely.

## 1. Required & Recommended Environment Variables

Set these on the backend host (never in frontend `VITE_*` variables):

| Variable | Required | Default | Purpose |
|---|---:|---|---|
| `GEMINI_API_KEY` | Yes (for indexing/search/Q&A) | `None` | Free-tier Gemini API key (backend-only). |
| `GITHUB_TOKEN` | No | `None` | Optional token for higher GitHub API rate limits (backend-only). |
| `CORS_ALLOWED_ORIGINS` | Yes in prod | `["http://localhost:5173","http://127.0.0.1:5173"]` | Explicit JSON list of allowed frontend origins. Never use `"*"`. |
| `DATABASE_URL` | Yes in prod (Neon) | `None` | Pooled Neon PostgreSQL connection string (backend-only). When unset, falls back to local SQLite. |
| `DIRECT_URL` | For migrations | `None` | Direct (non-pooled) Neon PostgreSQL connection string used by `scripts/migrate_sqlite_to_postgres.py`. |
| `DB_POOL_MIN_SIZE` | No | `1` | Minimum `psycopg_pool` connections per worker. |
| `DB_POOL_MAX_SIZE` | No | `4` | Maximum `psycopg_pool` connections per worker. |
| `KNOWLEDGE_DB_PATH` | No | `repomind_knowledge.db` | Local SQLite fallback path when `DATABASE_URL` is unset. |
| `SQLITE_BUSY_TIMEOUT_MS` | No | `5000` | SQLite busy timeout in milliseconds (fallback mode only). |
| `MAX_INDEXED_SNAPSHOTS` | No | `25` | Maximum number of distinct `(repository, commit_sha)` snapshots stored. |
| `SNAPSHOT_RETENTION_DAYS` | No | `7` (`0` disables) | Age threshold for lightweight snapshot expiry during `POST /api/repository/index`. |
| `RATE_LIMIT_ENABLED` | No | `true` | Enable in-memory IP rate limiting. |
| `RATE_LIMIT_INDEX_PER_MINUTE` | No | `3` | `POST /api/repository/index` limit per IP. |
| `RATE_LIMIT_ASK_PER_MINUTE` | No | `10` | `POST /api/query/ask` limit per IP. |
| `RATE_LIMIT_SEARCH_PER_MINUTE` | No | `20` | `POST /api/query/search` limit per IP. |
| `RATE_LIMIT_ANALYZE_PER_MINUTE` | No | `5` | `POST /api/repository/analyze` limit per IP. |
| `RATE_LIMIT_STRUCTURE_PER_MINUTE` | No | `5` | `POST /api/repository/structure` limit per IP. |
| `TRUST_PROXY_HEADERS` | No | `false` | Set `true` only behind a trusted reverse proxy. |
| `TRUSTED_PROXY_IPS` | No | `["127.0.0.1","::1"]` | Proxy IPs allowed to supply `X-Forwarded-For`. |

## 2. Server, Database & Worker Guidance

- **Neon PostgreSQL (primary):** Uses `psycopg[binary,pool]` (`psycopg==3.3.11`) with `prepare_threshold=None` for compatibility with Neon's PgBouncer pooled connection string (`DATABASE_URL`). Embeddings remain stored in float32 binary format (`BYTEA`).
- **One-time SQLite → Neon migration:** Run from `backend/` using the direct connection string (`DIRECT_URL`):
  ```bash
  .\venv\Scripts\python.exe scripts\migrate_sqlite_to_postgres.py
  ```
  The script reads SQLite strictly read-only (`?mode=ro`), is idempotent, and verifies row counts, vector dimensions, blob sizes, and foreign-key integrity.
- **In-memory rate limiter note:** Limits are **per process/instance** and are not shared across multiple workers or serverless instances. For single-host Uvicorn:
  ```bash
  uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 1
  ```
- **SQLite fallback:** When `DATABASE_URL` is unset, `ChunkStore` falls back to local SQLite with `PRAGMA journal_mode=WAL` and `PRAGMA busy_timeout=5000`.

## 3. HTTPS & Reverse Proxy

- Terminate **HTTPS** at the hosting platform or reverse proxy (Nginx / Caddy / Cloud LB).
- Configure a **request body size limit** at the proxy layer (e.g., `client_max_body_size 1m;` in Nginx).
- Forward `X-Forwarded-For` from the proxy and set `TRUST_PROXY_HEADERS=true` with explicit `TRUSTED_PROXY_IPS`.

## 4. API Documentation

- FastAPI Swagger (`/docs`) and ReDoc (`/redoc`) remain enabled for development and testing.
