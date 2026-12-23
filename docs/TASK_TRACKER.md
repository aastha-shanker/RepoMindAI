# Task Tracker

## Stage 1 — Project Foundation

- [x] Inspect the existing filesystem and project context.
- [x] Initialize Git without staging or committing.
- [x] Add `.gitignore` for environments, secrets, caches, and generated files.
- [x] Create `AGENTS.md`.
- [x] Create development, architecture, and task documentation.
- [x] Copy application source into `backend/app`.
- [x] Verify import and route registration from `backend/app`.
- [x] Verify FastAPI runtime and practical existing endpoints.
- [x] Confirm the legacy `backend/venv/app` remains preserved.

Stage 1 foundation is complete. The legacy source directory remains intentionally preserved pending separate approval for removal.

## Stage 2 — Reliable Repository Ingestion

### Stage 2.1 — Hygiene, Config, and Typed Models

- [x] Verify `python-dotenv` and `pydantic-settings` in the existing Python 3.11.9 venv.
- [x] Rename `backend/app/api/_init__.py` and `backend/app/api/routes/_init__.py` to `__init__.py`.
- [x] Create `backend/app/core/config.py` and `backend/.env.example`.
- [x] Create `backend/app/models/repository.py` preserving existing response fields/semantics with additive Stage 2 fields.
- [x] Remove duplicate `except` blocks and tighten `parse_github_url()` in `backend/app/api/routes/repository.py`.
- [x] Add and pass `backend/tests/test_stage2_1.py` (9/9 passing via `unittest`).
- [x] Update `docs/DEVELOPMENT_LOG.md`, `docs/ARCHITECTURE_DECISIONS.md`, and `docs/TASK_TRACKER.md`.

### Stage 2.2–2.5 — Deterministic GitHub Ingestion Hardening

- [x] Stage 2.2: Deterministic snapshot (`commit_sha`, `tree_sha`), SHA-pinned raw fetch, Git blob SHA-1 verification, shared `httpx.AsyncClient`, GitHub headers & token scoping.
- [x] Stage 2.3: Structured GitHub exceptions, rate-limit header parsing, explicit HTTP status mapping (`404`, `429` + `Retry-After`, `403`, `504`, `502`).
- [x] Stage 2.4: Extract `backend/app/services/file_filter.py` with expanded language-agnostic exclusions and safe `.env` templates.
- [x] Stage 2.5: Structured `CollectionDiagnostics`, bounded skipped samples, streaming `total_size_limit` budget enforcement, additive API response wiring, truncated tree HTTP `422` with snapshot metadata.
- [x] Deterministic `unittest` + `httpx.MockTransport` test suite (`backend/tests/test_stage2_ingestion.py`, 23/23 total tests passing).
- [x] Update `docs/DEVELOPMENT_LOG.md`, `docs/ARCHITECTURE_DECISIONS.md`, and `docs/TASK_TRACKER.md`.

### Stage 2.6 — Live GitHub Ingestion Verification

- [x] Verify `fastapi/fastapi` live ingestion (`commit_sha`, `tree_sha`, diagnostics, rate limit, SHA-1 checks).
- [x] Verify `facebook/react` live ingestion (`commit_sha`, `tree_sha`, diagnostics, rate limit, SHA-1 checks).
- [x] Verify `golang/go` live ingestion (`commit_sha`, `tree_sha`, diagnostics, rate limit, SHA-1 checks).
- [x] Update `docs/DEVELOPMENT_LOG.md` and `docs/TASK_TRACKER.md` with actual live results and observations.

Stage 2 is complete.

### Deferred from Stage 2

- [ ] Non-recursive tree traversal fallback for truncated trees.
- [ ] Live truncated-tree verification (HTTP 422 is verified via mocked test; none of the 3 tested repos returned `truncated: true`).
- [ ] Candidate prioritization refinement for large monorepos under `MAX_FILES=30`.
- [ ] Pygments `go.mod` → `modula-2` classification quirk.

## Stage 3 — Code Intelligence

- [x] Normalized Pydantic models (`backend/app/models/code_intelligence.py`).
- [x] Stage 3 parser settings (`backend/app/core/config.py`).
- [x] Extensible `ParserRegistry` (`backend/app/services/parser_registry.py`) using `tree-sitter-language-pack==2.2.0`.
- [x] `CodeParser` (`backend/app/services/code_parser.py`) for symbols, methods, imports, exports, references, and diagnostics.
- [x] `DependencyAnalyzer` (`backend/app/services/dependency_analyzer.py`) for `internal`, `external`, and `unresolved` imports.
- [x] `CodeIntelligenceService` (`backend/app/services/code_intelligence_service.py`) orchestration and count reconciliation.
- [x] Additive `POST /api/repository/structure` endpoint preserving Stage 2 `POST /api/repository/analyze`.
- [x] Warm local grammar cache for `python`, `javascript`, `typescript`, `tsx`, and `go`.
- [x] Comprehensive Stage 3 `unittest` suite (`backend/tests/test_stage3_code_intelligence.py`); 39/39 total backend tests passing.
- [x] Update `docs/DEVELOPMENT_LOG.md`, `docs/ARCHITECTURE_DECISIONS.md`, and `docs/TASK_TRACKER.md`.

Stage 3 is complete.

## Stage 4 — Searchable Knowledge & RAG

- [x] Stage 4 settings in `backend/app/core/config.py` and `backend/.env.example`.
- [x] Chunk, search, citation, answer, and index models (`backend/app/models/code_chunk.py`).
- [x] Persistent SQLite `ChunkStore` with float32 BLOB vectors, cosine similarity, metadata filters, and idempotent `(repository, commit_sha)` indexing (`backend/app/repositories/chunk_store.py`).
- [x] Boundary-aware `ChunkingService` with deterministic SHA-256 `chunk_id` (`backend/app/services/chunking_service.py`).
- [x] Provider-independent `EmbeddingProvider` & `GeminiEmbeddingProvider` with batching and safe errors (`backend/app/services/embedding_service.py`).
- [x] `RetrievalService` with metadata filtering and empty-index short-circuit (`backend/app/services/retrieval_service.py`).
- [x] Provider-independent `LLMProvider`, `GeminiLLMProvider`, and grounded `AnswerService` with `<evidence>` prompt-injection rules and insufficient-evidence handling (`backend/app/services/answer_service.py`).
- [x] API routes `POST /api/repository/index`, `POST /api/query/search`, and `POST /api/query/ask` registered in `backend/app/main.py`.
- [x] Deterministic mocked-provider & ASGI test suite (`backend/tests/test_stage4_rag.py`); 49/49 total backend tests passing.
- [x] Update `docs/DEVELOPMENT_LOG.md`, `docs/ARCHITECTURE_DECISIONS.md`, and `docs/TASK_TRACKER.md`.

Stage 4 implementation and cleanup are complete (mocked-provider verified; live Gemini API verification pending `GEMINI_API_KEY`).

### Stage 4 Cleanup

- [x] Exclude `*.db`, `*.db-wal`, and `*.db-shm` in root `.gitignore`.
- [x] Replace import-time `ChunkStore` creation in `backend/app/api/routes/query.py` with lazy initialization.
- [x] Add regression test verifying importing `app.main` does not create a SQLite database file.
- [x] Remove outdated Stage 1 deferred items now implemented in Stages 3 and 4.
- [x] Migrate Gemini embedding default to `gemini-embedding-001` (live single-vector smoke test verified: 3072 dims).
- [x] Add embedding rate-limit handling, `Retry-After`/`retryDelay` parsing, bounded backoff retries, batch pacing, and HTTP `429` mapping (54/54 mocked/unit tests passing).
- [x] Migrate Gemini LLM default to `gemini-3.5-flash-lite` and verify live grounded `POST /api/query/ask` against indexed `psf/requests` (HTTP `200`, `grounded=True`, 3 citations).

## Stage 5 — Advanced Repository Intelligence

- [x] Add additive Stage 5 config defaults (`backend/app/core/config.py`).
- [x] Extend Pydantic models for provenance, snapshots, dependencies, and commit diffs (`backend/app/models/code_chunk.py`).
- [x] Persist `file_dependencies` and `symbol_references` atomically per `(repository, commit_sha)` in `ChunkStore` (`backend/app/repositories/chunk_store.py`).
- [x] Implement cycle-safe `DependencyGraph` traversal (`backend/app/services/dependency_graph.py`).
- [x] Implement `CommitDiffService` for commit comparison and dependency impact analysis (`backend/app/services/commit_diff_service.py`).
- [x] Upgrade `RetrievalService` with dependency-aware expansion, symbol-aware search/boosting, parent/adjacent context expansion, deduplication, and context char limits.
- [x] Upgrade `AnswerService` with relation provenance in `<evidence>` headers, context capping, and provenance-enriched citations.
- [x] Add API endpoints `GET /api/repository/snapshots`, `GET /api/repository/dependencies`, and `POST /api/repository/compare`; extend `/api/repository/index`, `/api/query/search`, and `/api/query/ask` additively.
- [x] Add deterministic Stage 5 tests (`backend/tests/test_stage5_intelligence.py`); 58/58 total backend tests passing.
- [x] Update `docs/DEVELOPMENT_LOG.md`, `docs/ARCHITECTURE_DECISIONS.md` (`ADR-011`, `ADR-012`), and `docs/TASK_TRACKER.md`.
- [x] Final Stage 5 validation: audited live `psf/requests` (`src/requests/*.py`: 320 symbols, 83 internal deps, 0 unresolved), fixed Python `src/`-layout absolute import resolution, added regression test (`59/59` passing), confirmed existing SQLite snapshot preserved.

Stage 5 is complete and backend is ready for frontend development.

## Stage 6.1 — Frontend Foundation & Homepage

- [x] Scaffold React + Vite + Tailwind CSS 4 + React Router + Lucide React + `react-i18next` inside `frontend/`.
- [x] Author complete English (`en.json`) and Japanese (`ja.json`) translation dictionaries with `localStorage` persistence.
- [x] Implement warm-white minimalist navigation, mobile drawer, Hero with validated GitHub URL input (no fake API calls), custom dotted `NetworkVisual` SVG, 4-step How It Works, 8-capability Features, Docs overview page, and Footer.
- [x] Verify `npm install`, `npm run build` (5.36s), and `validateGitHubRepoUrl` checks.
- [x] Update `docs/DEVELOPMENT_LOG.md` and `docs/TASK_TRACKER.md`.

## Stage 6.2 — Repository Dashboard & Backend Integration

- [x] Remove frontend Documentation page, `/docs` route, and Navbar/Footer docs links (backend Swagger/OpenAPI preserved).
- [x] Configure Vite `/api` proxy and `VITE_API_BASE_URL` support (`frontend/vite.config.js`, `frontend/.env.example`).
- [x] Create centralized `apiClient.js` integrating all 6 backend endpoints with structured `ApiError` handling.
- [x] Wire `HeroSection.jsx` to live `POST /api/repository/index` with loading, duplicate-submit guard, error/Retry-After display, and navigation to `/workspace/:owner/:repo`.
- [x] Build `WorkspacePage.jsx` with repository header, commit selector, and 5 modular tabs (`OverviewTab`, `SearchTab`, `AskTab`, `DependenciesTab`, `CompareTab`).
- [x] Update English and Japanese dictionaries with full parity (`159` keys each).
- [x] Verify `npm run build` (`5.21s`), API client unit checks (`6` endpoints + error paths), and i18n parity.
- [x] Support optional `commit_sha` indexing (`POST /api/repository/index` + `GitHubService.resolve_commit`), prevent identical commit selection in `CompareTab.jsx`, and allow indexing another commit directly from the comparison tab (`60/60` backend tests passing, `npm run build` `5.56s`).
- [x] V1 Repository Overview redesign: removed Commit Comparison from V1 frontend UI (backend preserved for V2), limited workspace tabs to `Overview`, `Code Search`, `Ask Repository`, `Dependencies`, redesigned `OverviewTab.jsx` with real dependency-derived intelligence + opt-in grounded RAG summary + collapsible Snapshot Details (`npm run build` `5.45s`, `151` EN/JA keys).
- [x] Stage 6.3 Frontend QA Audit (read-only): verified `npm run build` (`5.94s`), `151` EN/JA keys parity, API schema alignment, and identified 6 prioritized findings (2 Medium, 4 Low) for approval before fixes.
- [x] Stage 6.4 Frontend QA Fixes: added configurable `CORSMiddleware` (`61/61` backend tests passing), reset stale tab state on `(repository, commitSha)` changes, clamped `topK` (`1..20`), added `AbortController` timeouts (`30s` / `180s` for indexing), fixed null citation links & Snapshot Details chevron, and redirected unknown routes to `/` (`npm run build` `5.44s`).
- [x] Live Vite-to-FastAPI proxy verification (`/` `200`, `/health` `200`, `/snapshots` `200`, `/dependencies` `200`, `/search` `200`, `/ask` `200` `grounded=True`).
- [x] Stages 6.5–6.7 V1 Pre-Deployment Hardening: in-memory per-IP rate limiting (`429` + `Retry-After`, trusted-proxy check), SQLite WAL mode + `busy_timeout=5000`, `MAX_INDEXED_SNAPSHOTS=25` storage cap (`507` on new, re-index allowed), `backend/DEPLOYMENT.md` (`68/68` backend tests passing, `npm run build` `5.81s`).
- [x] Stage 6.8 Database Storage Audit & V1 Simplification: audited 4 SQLite tables (zero redundant URLs), added `SNAPSHOT_RETENTION_DAYS=7` lightweight expiry cleanup on index, transactional cascading `delete_snapshot()`, and `DELETE /api/repository/snapshot` (`70/70` backend tests passing, `npm run build` `5.93s`, all 3 live snapshots intact).
- [x] Remove legacy `backend/venv/app/` after verifying zero code references, authoritative `backend/requirements.txt`, Python `3.11.9` interpreter, `app.main` import, and `70/70` passing tests.
- [x] Stage 6.9 SQLite to Neon PostgreSQL migration: added `psycopg[binary,pool]`, `PostgresChunkStore` with `BYTEA` float32 embeddings and `ON DELETE CASCADE`, `DATABASE_URL`/`DIRECT_URL` config, lazy store selection with SQLite fallback, repeatable read-only migration script (`4` repos, `453` chunks, `140` deps, `872` refs, `0` orphans), live Neon parity/CRUD/search checks, `70/70` backend tests passing, and `npm run build` passing (`6.64s`).
- [x] Update `docs/DEVELOPMENT_LOG.md`, `docs/TASK_TRACKER.md`, and `backend/DEPLOYMENT.md`.

## Explicitly deferred

- [ ] Vercel deployment config (`vercel.json` / serverless entrypoint wrapper) and live deployment.
- [ ] V2: Commit Comparison & Change Impact Analysis UI (backend endpoints and tests preserved).
- [ ] Backend persisted file-tree & language-breakdown endpoint for Overview (currently only dependency edges are persisted per snapshot).
- [ ] Stage 6.5 live Chrome browser visual/console QA (blocked on enabling Chrome remote debugging at `chrome://inspect/#remote-debugging`).
- [ ] Unrelated refactoring or product improvements.
