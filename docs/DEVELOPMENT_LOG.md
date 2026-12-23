# Development Log

## 2026-12-22 — Stage 1 project foundation

### Initial state

- `PROJECT_CONTEXT.md` was inspected and preserved unchanged.
- The backend application source was located under `backend/venv/app`.
- `frontend/` was empty.
- No Git repository, `.gitignore`, tests, or foundation documentation existed.
- The active virtual environment was `backend/venv` using Python 3.11.9.
- `backend/requirements.txt` contained the declared dependencies; `backend/venv/app/requirements.txt` was empty.

### Approved foundation work

- Initialized Git without staging or committing files.
- Added repository ignore rules for the virtual environment, secrets, caches, and generated files.
- Added development guidance and project documentation.
- Copied application source into `backend/app` while preserving `backend/venv/app`.

### Completed verification

- The copied Python source files match the corresponding legacy source files by SHA-256.
- The application imports from `backend/app` using the existing Python 3.11.9 environment.
- FastAPI route registration was inspected from the copied application.
- No test files were found, so no automated test suite was run.
- The copied application started successfully with Uvicorn on `127.0.0.1:8765`.
- Live requests returned HTTP 200 for `/`, `/health`, `/docs`, and `/openapi.json`.
- The original `backend/venv/app` directory remains present and unchanged.

### Notes

FastAPI route introspection exposed internal included-router objects in this dependency environment, so route behavior was verified through the live ASGI server instead. No product code was changed to address this, because the endpoints worked correctly.

### Verification policy

Import, route, runtime, endpoint, and test results will be recorded below after execution. No result is marked verified until the check has actually run.

## 2026-12-22 — Stage 2.1: Hygiene, Config, and Typed Models

### What changed

- Renamed empty single-underscore package marker files `backend/app/api/_init__.py` and `backend/app/api/routes/_init__.py` to `__init__.py`.
- Added `backend/app/core/config.py` with `pydantic-settings` `Settings` and cached `get_settings()` for GitHub URLs, optional `GITHUB_TOKEN`, User-Agent, HTTP timeouts, and ingestion limits.
- Added `backend/.env.example` documenting optional environment-variable configuration (no secrets).
- Added `backend/app/models/repository.py` defining `RateLimitInfo`, `SkippedFileEntry`, `CollectionDiagnostics`, and `AnalyzeRepositoryResponse` while preserving existing response field names and semantics with additive optional Stage 2 fields.
- Cleaned up `backend/app/api/routes/repository.py` by removing duplicate unreachable `except HTTPException` and `except ValueError` blocks and tightening `parse_github_url()` to reject dot-only segments (`.`, `..`) and empty/dot-only repository names after removing `.git`, while preserving single trailing-slash compatibility.
- Added `backend/tests/test_stage2_1.py` using Python's built-in `unittest`.

### Why it changed

- Establish explicit Python packages, typed configuration and response contracts, and deterministic unit-test scaffolding before modifying GitHub ingestion logic in Substages 2.2–2.5.

### Files affected

- Renamed: `backend/app/api/_init__.py` → `backend/app/api/__init__.py`
- Renamed: `backend/app/api/routes/_init__.py` → `backend/app/api/routes/__init__.py`
- Created: `backend/app/core/config.py`
- Created: `backend/app/models/repository.py`
- Created: `backend/.env.example`
- Created: `backend/tests/test_stage2_1.py`
- Modified: `backend/app/api/routes/repository.py`
- Updated: `docs/DEVELOPMENT_LOG.md`, `docs/ARCHITECTURE_DECISIONS.md`, `docs/TASK_TRACKER.md`

### Alternatives considered

- Keeping hardcoded constants on `GitHubService` and untyped dict responses was rejected because `pydantic-settings` and `pydantic` are already installed and typed models make diagnostics and tests reliable.
- Adding `pytest` was rejected to avoid modifying `backend/requirements.txt` (ADR-002 / ADR-004).
- Accepting `/tree/<branch>` subpaths in `parse_github_url()` was deferred to keep URL parsing strict and unambiguous.

### Tests and verification performed

- Verified venv packages via `backend\venv\Scripts\python.exe`: Python `3.11.9`, `python-dotenv` installed, `pydantic-settings 2.16.4`.
- Attempted `.\venv\Scripts\python.exe -m unittest discover -s tests -t . -v` from `backend/`; failed because `backend/tests/` has no `__init__.py` (ImportError: Start directory is not importable).
- Ran `.\venv\Scripts\python.exe -m unittest discover -s tests -v` from `backend/`; all 9 tests passed in 0.008s:
  - `app.api` and `app.api.routes` resolve to `__init__.py`
  - `app.main.app` imports cleanly (`RepoMind AI`)
  - `parse_github_url` valid cases (including single trailing slash and `.git` suffix) and invalid cases (extra segments, double trailing slash, query params, fragments, dot-only segments, empty repo after `.git`)
  - `Settings` defaults, env-var overrides with `_env_file=None`, and `get_settings()` return type
  - `AnalyzeRepositoryResponse` backward-compatible fields and optional additive Stage 2 fields
- Not modified: `backend/venv/app/`, `backend/requirements.txt`, `backend/app/services/github_service.py`, `backend/app/models/repository_file.py`.

### Remaining work

- Stage 2.2: Deterministic commit/tree SHA resolution, SHA-pinned raw fetching, local Git blob SHA-1 verification, and shared `httpx.AsyncClient` (awaiting separate approval).
- Stage 2.3: Structured GitHub error handling and rate-limit header awareness.
- Stage 2.4: Extract `backend/app/services/file_filter.py` and expand language-agnostic exclusions.
- Stage 2.5: Wire `CollectionDiagnostics`, `commit_sha`, `tree_sha`, and `rate_limit` into `POST /api/repository/analyze`.
- Stage 2.6: Full mock-based integration tests and selected live public repository verification.

## 2026-12-22 — Stage 2.2–2.5: Deterministic GitHub Ingestion Hardening

### What changed

- **Stage 2.4 — Language-agnostic file filtering (`backend/app/services/file_filter.py`):**
  - Extracted path filtering into `FileFilter` and `FilterDecision(exclude, reason)`.
  - Expanded exclusions for build/cache/tooling directories (including `.pytest_cache`, `.mypy_cache`, `.ruff_cache`, `target`, `out`, `.terraform`, `.gradle`, `*.egg-info`), lockfiles (`uv.lock`, `go.sum`, `composer.lock`, `gemfile.lock`, etc.), minified/source-map/compiled artifacts, sensitive files (`.npmrc`, `.pypirc`, `.netrc`, `id_dsa`, `id_ecdsa`, `credentials.*`, `secrets.*`, `service-account.json`), private keys/certificates, database files, and known binary extensions.
  - Preserved safe environment templates (`.env.example`, `.env.sample`, `.env.template`).
  - Kept filtering strictly language-agnostic with no programming-language allowlist; unknown extensions remain eligible.
- **Stage 2.2 — Deterministic snapshot ingestion (`backend/app/services/github_service.py`):**
  - Added `resolve_branch_commit()` to resolve `default_branch` to immutable `(commit_sha, tree_sha)` via `GET /repos/{owner}/{repo}/branches/{branch}`.
  - Updated `get_repository_tree()` to fetch recursive trees using `tree_sha` instead of the mutable branch name.
  - Pinned raw file fetches to `https://raw.githubusercontent.com/{owner}/{repo}/{commit_sha}/{encoded_path}`.
  - Added `compute_git_blob_sha()` (`sha1(b"blob " + str(len(content)).encode("ascii") + b"\0" + content)`) and rejected files whose computed SHA-1 does not match the tree entry's blob SHA (`sha_mismatch`).
  - Added `ingest_repository()` sharing a single `httpx.AsyncClient` across metadata, branch resolution, tree fetch, and raw content collection.
  - Added standard headers (`Accept`, `User-Agent`, `X-GitHub-Api-Version`) and optional `Authorization: Bearer <token>` on GitHub API requests only (never sent to `raw.githubusercontent.com`).
  - Retained `detect_file_type()` inside `GitHubService` (best-effort, independent of eligibility).
- **Stage 2.3 — Structured error handling & rate-limit awareness:**
  - Added `parse_rate_limit_headers()` extracting `limit`, `remaining`, `reset_at`, and `retry_after_seconds`.
  - Added structured exceptions: `GitHubServiceError`, `GitHubNotFoundError`, `GitHubRateLimitError`, `GitHubForbiddenError`, `GitHubUpstreamError`, `GitHubTimeoutError`, `GitHubConnectionError`.
  - Mapped exceptions in `backend/app/api/routes/repository.py` to HTTP `404`, `429` (forwarding `Retry-After` when present), `403`, `504` (timeout), and `502` (connection/upstream failure) without exposing tokens or upstream response bodies.
  - No indefinite retries or blocking sleeps introduced.
- **Stage 2.5 — Collection diagnostics & API wiring:**
  - Replaced silent `return None` skips with typed `CollectionDiagnostics` tracking `total_tree_entries`, `total_blobs_in_tree`, `non_blob_entries`, `excluded_by_filter`, `filter_reason_counts`, `skipped_empty_or_oversized`, `deferred_by_file_limit`, `candidate_files`, `collected_files`, `failed_or_rejected_files`, `collection_reason_counts`, bounded `skipped_samples`, and `truncated`.
  - Enforced `max_total_size_bytes` budget under an `asyncio.Lock` during collection as well as during final aggregation so oversized/excess content is not retained.
  - Wired `AnalyzeRepositoryResponse` as `response_model` on `POST /api/repository/analyze`, preserving all existing field names and semantics while adding `commit_sha`, `tree_sha`, `diagnostics`, and `rate_limit`.
  - Retained HTTP `422` for truncated trees with snapshot details (`repository`, `default_branch`, `commit_sha`, `tree_sha`, `truncated`, `total_files_in_tree`).

### Why it changed

- Ensure repository ingestion is reproducible against a fixed commit snapshot, verified against Git blob SHAs, transparent about skipped/rejected files, resilient to GitHub error and rate-limit responses, and decoupled from language detection.

### Files affected

- Created: `backend/app/services/file_filter.py`
- Created: `backend/tests/test_stage2_ingestion.py`
- Modified: `backend/app/services/github_service.py`
- Modified: `backend/app/api/routes/repository.py`
- Updated: `docs/DEVELOPMENT_LOG.md`, `docs/ARCHITECTURE_DECISIONS.md`, `docs/TASK_TRACKER.md`
- Untouched: `backend/venv/app/`, `backend/requirements.txt`, `backend/app/core/config.py`, `backend/app/models/repository.py`, `backend/app/models/repository_file.py`.

### Tests and verification performed

- First attempted `.\venv\Scripts\python.exe -m unittest discover -s tests -v` inside the sandbox; synchronous tests passed, while async tests using `httpx.MockTransport` hung because Windows sandbox blocks asyncio's loopback self-pipe (`socketpair`). Confirmed with a minimal `asyncio.run` + `httpx.MockTransport` probe.
- Re-ran the exact same command outside the sandbox: `.\venv\Scripts\python.exe -m unittest discover -s tests -v` from `backend/`.
- Actual result: **Ran 23 tests in 0.672s — OK** (9 Stage 2.1 tests + 14 Stage 2.2–2.5 tests covering `FileFilter`, Git blob SHA-1, rate-limit header parsing, commit/tree SHA pinning, shared `AsyncClient`, API vs raw headers, diagnostic count reconciliation, `total_size_limit`, error exception mapping, ASGI route integration, truncated tree HTTP 422, and HTTP error status mapping).

### Remaining limitations

- Live public repository verification (with real GitHub API responses across Python, JS/TS, and Go repos) has not been executed yet.
- Non-recursive tree traversal fallback for truncated trees remains deferred.
- Pre-fetch binary extension filtering is a best-effort optimization; unknown binary extensions are still caught post-fetch by NUL-byte and UTF-8 checks.
- Stage 3 features (Tree-sitter parsing, embeddings, vector storage, RAG, LLM integration, database persistence, frontend) are not implemented.

## 2026-12-22 — Stage 2.6: Live GitHub Ingestion Verification

### What was verified

Executed live end-to-end ingestion requests through the FastAPI ASGI app (`POST /api/repository/analyze` via `httpx.ASGITransport`) using `backend\venv\Scripts\python.exe` with no GitHub token and no paid services:

- `https://github.com/fastapi/fastapi`
  - HTTP `200`, canonical repo `fastapi/fastapi`, branch `master`
  - `commit_sha`: `0f9912b1f0a000a9efe511d73e93e867a55cfebe`
  - `tree_sha`: `e9385a568bb3a53def8a7c1428d4bfb049404651`
  - `truncated`: `false`
  - Tree: `3745` entries (`3306` blobs, `439` non-blobs)
  - Diagnostics: `excluded_by_filter=192` (`binary_extension: 191`, `lockfile: 1`), `skipped_empty_or_oversized=194` (`empty_file: 188`, `file_too_large: 6`), `deferred_by_file_limit=2890`, `candidate_files=30`, `collected_files=30`, `failed_or_rejected_files=0`, `total_source_size_bytes=389992`
  - Detected languages: `python: 16`, `yaml: 7`, `unknown: 4`, `markdown: 2`, `toml: 1`
  - Detected file types: `source_code: 16`, `configuration: 8`, `text: 4`, `documentation: 2`
  - Rate limit: `limit=60`, `remaining=56`, `reset_at=1797961414`
- `https://github.com/facebook/react`
  - HTTP `200`, canonical repo `react/react`, branch `main`
  - `commit_sha`: `0572957be4b113c763d7345f58ccfa79de80bc0e`
  - `tree_sha`: `6a26064ba6bd892b62f7bbcc48dcc82f324ff420`
  - `truncated`: `false`
  - Tree: `7998` entries (`7353` blobs, `645` non-blobs)
  - Diagnostics: `excluded_by_filter=176` (`generated_or_minified: 78`, `lockfile: 49`, `binary_extension: 47`, `sensitive_file: 2`), `skipped_empty_or_oversized=2` (`empty_file: 1`, `file_too_large: 1`), `deferred_by_file_limit=7145`, `candidate_files=30`, `collected_files=30`, `failed_or_rejected_files=0`, `total_source_size_bytes=34959`
  - Detected languages: `json: 16`, `markdown: 13`, `toml: 1`
  - Detected file types: `configuration: 17`, `documentation: 13`
  - Rate limit: `limit=60`, `remaining=50`, `reset_at=1797961414`
- `https://github.com/golang/go`
  - HTTP `200`, canonical repo `golang/go`, branch `master`
  - `commit_sha`: `282cd3283846a96e860bb55599e9c001bf81d226`
  - `tree_sha`: `bd76449d50d2b86139f8e837a1a3f251ca4e3c1e`
  - `truncated`: `false`
  - Tree: `18688` entries (`16820` blobs, `1868` non-blobs)
  - Diagnostics: `excluded_by_filter=1497` (`excluded_directory: 1236`, `binary_extension: 189`, `private_key_or_cert: 31`, `generated_or_minified: 23`, `lockfile: 18`), `skipped_empty_or_oversized=44` (`file_too_large: 33`, `empty_file: 11`), `deferred_by_file_limit=15249`, `candidate_files=30`, `collected_files=30`, `failed_or_rejected_files=0`, `total_source_size_bytes=66622`
  - Detected languages: `markdown: 15`, `modula-2: 15` (see observation below)
  - Detected file types: `documentation: 15`, `source_code: 15`
  - Rate limit: `limit=60`, `remaining=47`, `reset_at=1797961414`

### Observations (no blocking Stage 2 bugs found)

- All 3 repositories completed in ~16 seconds total with `0` failed/rejected candidates and `0` SHA-1 mismatches.
- All diagnostic count reconciliation invariants held exactly for all 3 repositories.
- None of the 3 repositories returned `truncated: true` from GitHub's recursive tree endpoint, so HTTP `422` truncation handling remains verified via the deterministic mocked test (`test_analyze_endpoint_truncated_tree_returns_422_with_snapshot_info`), not a live truncated repo.
- **Pygments quirk:** `go.mod` files in `golang/go` are detected by Pygments as `modula-2` (because `.mod` is the Modula-2 extension). This did not break ingestion or SHA verification; noted for future detection refinement.
- **Candidate prioritization note:** Because `PRIORITY_FILENAMES` sorts `README.md`, `package.json`, `go.mod`, etc. ahead of all other files regardless of depth, `MAX_FILES=30` fills primarily with nested manifests/READMEs on large monorepos (`facebook/react` and `golang/go`). Worth revisiting in a later stage.

### Code changes

- No application code bugs required fixing during Stage 2.6; only documentation was updated.

### Remaining work

- Stage 2 is complete.
- Deferred: non-recursive tree traversal fallback for truncated trees; candidate prioritization refinement; Pygments `go.mod` classification refinement.
- Stage 3 (not started): Tree-sitter parsing, embeddings, vector storage, RAG, LLM integration, database persistence, frontend.

## 2026-12-22 — Stage 3: Code Intelligence

### What changed

- Added Stage 3 configuration fields in `backend/app/core/config.py`: `parser_timeout_ms` (`2000`), `parser_max_source_bytes` (`512000`), and `parser_max_snippet_chars` (`1000`).
- Added normalized Pydantic models in `backend/app/models/code_intelligence.py`: `SourceLocation` (1-based inclusive), `CodeSymbol`, `SymbolReference`, `ImportStatement`, `ExportStatement`, `FileDependency`, `ParseDiagnostic`, `FileAnalysis`, and `RepositoryAnalysis`.
- Added extensible `ParserRegistry` and `TreeSitterLanguagePackBackend` in `backend/app/services/parser_registry.py` using `tree-sitter-language-pack==2.2.0` (`detect_language_from_path`, `get_language`, `process`), with lazy grammar caching and graceful `unsupported_language` / `parser_unavailable` outcomes (no hardcoded programming-language allowlist).
- Added `CodeParser` in `backend/app/services/code_parser.py` extracting symbols (classes, interfaces, structs, functions, methods with `parent_id`/`parent_name` linkage and bounded snippets), imports, exports, best-effort import & call references (using cached `tree_sitter.Parser(language)`), and diagnostics (including `metrics.error_count > 0` detection for malformed syntax → `partial`).
- Added `DependencyAnalyzer` and `extract_module_specifier()` in `backend/app/services/dependency_analyzer.py` resolving Python, JavaScript/TypeScript/TSX, Go, and generic relative imports into `internal`, `external`, or `unresolved` `FileDependency` edges.
- Added `CodeIntelligenceService` in `backend/app/services/code_intelligence_service.py` orchestrating per-file parsing and cross-file dependency analysis with summary count reconciliation.
- Added additive endpoint `POST /api/repository/structure` (`response_model=RepositoryAnalysis`) in `backend/app/api/routes/repository.py`, leaving Stage 2 `POST /api/repository/analyze` completely unchanged.
- Added deterministic unit and real Tree-sitter integration tests in `backend/tests/test_stage3_code_intelligence.py`.

### Why it changed

- Transform RepoMind AI from a file collector into a structured, language-agnostic code intelligence system ready for Stage 4 indexing/retrieval without introducing Stage 4 dependencies.

### Files affected

- Created: `backend/app/models/code_intelligence.py`
- Created: `backend/app/services/parser_registry.py`
- Created: `backend/app/services/code_parser.py`
- Created: `backend/app/services/dependency_analyzer.py`
- Created: `backend/app/services/code_intelligence_service.py`
- Created: `backend/tests/test_stage3_code_intelligence.py`
- Modified: `backend/app/core/config.py`
- Modified: `backend/app/api/routes/repository.py`
- Updated: `docs/DEVELOPMENT_LOG.md`, `docs/ARCHITECTURE_DECISIONS.md`, `docs/TASK_TRACKER.md`
- Untouched: `backend/venv/app/`, `backend/requirements.txt`, `backend/app/services/github_service.py`, `backend/app/services/file_filter.py`, `backend/tests/test_stage2_*.py`.

### Tests and verification performed

- Warmed local `tree-sitter-language-pack==2.2.0` grammar cache for `python`, `javascript`, `typescript`, `tsx`, and `go` (all 5 loaded as `Language`).
- Ran complete backend test suite unsandboxed (`Set-Location backend; .\venv\Scripts\python.exe -m unittest discover -s tests -v`):
  - **Result:** `Ran 39 tests in 0.648s — OK` (9 Stage 2.1 + 14 Stage 2.2–2.5 + 16 Stage 3 tests).
  - Verified real Tree-sitter parsing on Python, JavaScript, TypeScript, TSX, Go, and malformed Python (`partial` status with error diagnostic and preserved symbol).
  - Verified `ParserRegistry` offline detection (including `go.mod → gomod` and unknown extension `→ None`), caching, and `parser_unavailable` / `unsupported_language` handling.
  - Verified `CodeParser` oversized file (`skipped_too_large`), exception (`failed`), and unsupported language handling.
  - Verified `DependencyAnalyzer` module specifier extraction and `internal` / `external` / `unresolved` classification for Python, TS, and Go.
  - Verified `POST /api/repository/structure` (HTTP `200` with `RepositoryAnalysis` and truncated-tree HTTP `422`) via `httpx.ASGITransport`.

### Remaining work and known limitations

- `tree-sitter-language-pack==2.2.0` downloads grammar bundles on demand; fresh offline environments without a warmed cache will report `parser_unavailable` gracefully rather than crashing.
- Go `struct` declarations were not emitted as top-level `StructureItem` entries by `tslp.process()` in our probe (methods and functions were); noted for future query refinement if needed.
- Call reference extraction is best-effort AST traversal within a single file; cross-file symbol resolution and full call graphs are future work.
- Stage 4 (embeddings, vector storage, RAG, LLM integration, database persistence) and frontend are not started.

## 2026-12-22 — Stage 4: Searchable Knowledge & RAG

### What changed

- Added Stage 4 settings in `backend/app/core/config.py` and documented them in `backend/.env.example`: `knowledge_db_path`, `chunk_max_chars`, `chunk_overlap_lines`, `embedding_provider`, `embedding_model` (`text-embedding-004`), `embedding_batch_size`, `embedding_timeout_seconds`, `llm_provider`, `llm_model` (`gemini-2.0-flash`), `llm_timeout_seconds`, `gemini_api_key`, `retrieval_default_top_k`, `retrieval_max_top_k`, and `retrieval_min_score`.
- Added Pydantic models in `backend/app/models/code_chunk.py`: `CodeChunk`, `IndexedChunkRecord`, `SearchFilters`, `SearchResult`, `SearchResponse`, `Citation`, `AnswerResponse`, and `IndexRepositoryResponse`.
- Added persistent SQLite vector + metadata store in `backend/app/repositories/chunk_store.py` (`ChunkStore`, `cosine_similarity`, float32 `struct` BLOB packing). Indexing is atomic and idempotent per `(repository, commit_sha)` so re-indexing replaces existing records without duplicates.
- Added `ChunkingService` and deterministic SHA-256 `compute_chunk_id()` in `backend/app/services/chunking_service.py`: prefers symbol boundaries (skipping oversized container bodies in favor of child methods), heading boundaries for Markdown docs, and overlapping line-window fallback for oversized/unsupported/generic files.
- Added provider-independent `EmbeddingProvider` protocol, `GeminiEmbeddingProvider` (batched Gemini REST `batchEmbedContents` via `httpx`, free tier compatible, no extra SDK), and `create_embedding_provider()` in `backend/app/services/embedding_service.py`. Fails safely with `EmbeddingProviderUnavailableError` when `GEMINI_API_KEY` is unset and never leaks keys or raw upstream errors.
- Added `RetrievalService` in `backend/app/services/retrieval_service.py` supporting `repository`, `file_path`, `language`, and `commit_sha` filters, `top_k` and `min_score` bounds, and short-circuiting cleanly on empty indexes without calling the embedding provider.
- Added provider-independent `LLMProvider` protocol, `GeminiLLMProvider` (Gemini REST `generateContent` via `httpx`, free tier model default), `create_llm_provider()`, and `AnswerService` in `backend/app/services/answer_service.py`. Wraps retrieved snippets inside `<evidence>` tags with prompt-injection rules, requires `[file:start-end]` citations, and returns `insufficient_evidence=True` without invoking the LLM when no relevant evidence exists.
- Added `backend/app/api/routes/query.py` and registered it in `backend/app/main.py`:
  - `POST /api/repository/index`
  - `POST /api/query/search`
  - `POST /api/query/ask`
  All existing endpoints (`/`, `/health`, `/api/repository/analyze`, `/api/repository/structure`) remain unchanged.
- Added deterministic unit and ASGI tests in `backend/tests/test_stage4_rag.py` using mocked providers and temporary SQLite databases.

### Why it changed

- Complete the MVP backend pipeline from GitHub ingestion (Stage 2) and Tree-sitter code intelligence (Stage 3) through chunking, persistent vector indexing, semantic retrieval, and evidence-grounded RAG Q&A with zero new dependencies.

### Files affected

- Created: `backend/app/models/code_chunk.py`
- Created: `backend/app/repositories/__init__.py`
- Created: `backend/app/repositories/chunk_store.py`
- Created: `backend/app/services/chunking_service.py`
- Created: `backend/app/services/embedding_service.py`
- Created: `backend/app/services/retrieval_service.py`
- Created: `backend/app/services/answer_service.py`
- Created: `backend/app/api/routes/query.py`
- Created: `backend/tests/test_stage4_rag.py`
- Modified: `backend/app/core/config.py`
- Modified: `backend/app/main.py`
- Modified: `backend/.env.example`
- Updated: `docs/DEVELOPMENT_LOG.md`, `docs/ARCHITECTURE_DECISIONS.md`, `docs/TASK_TRACKER.md`
- Untouched: `backend/venv/app/`, `backend/requirements.txt`, Stage 2 & Stage 3 services and tests.

### Tests and verification performed

- Ran full backend test suite unsandboxed (`Set-Location backend; .\venv\Scripts\python.exe -m unittest discover -s tests -v`):
  - **Result:** `Ran 49 tests in 2.562s — OK`
  - Stage 2.1: 9/9 passed
  - Stage 2.2–2.5: 14/14 passed
  - Stage 3: 16/16 passed
  - Stage 4: 10/10 passed (covering chunk boundaries, oversized splitting, deterministic SHA-256 IDs, `GeminiEmbeddingProvider` batching & error safety, `GeminiLLMProvider` success & error handling, provider factory `unavailable` errors without API keys, SQLite persistence & idempotent re-indexing, cosine similarity ranking & edge cases, metadata filtering, empty-index short-circuit, grounded RAG prompt & citations, insufficient-evidence behavior, and ASGI integration tests for `/api/repository/index`, `/api/query/search`, `/api/query/ask`, truncated tree `422`, and unconfigured LLM `503`).
- **Important distinction:** All Stage 4 embedding and LLM provider tests used deterministic mocked providers / `httpx.MockTransport`. **No live Gemini API calls were executed** (no `GEMINI_API_KEY` configured).

### Remaining work and known limitations

- Live end-to-end verification against free-tier Gemini embeddings and generation APIs requires a user-supplied `GEMINI_API_KEY`.
- SQLite exact cosine similarity is well-suited for prototype/MVP repositories; large multi-repository deployments may later swap `ChunkStore` for PostgreSQL + `pgvector` or ChromaDB.
- Stage 5 (hardening/deployment/observability) and frontend (`frontend/`) are not started.

## 2026-12-22 — Stage 4 Cleanup

### What changed

- Added `*.db`, `*.db-wal`, and `*.db-shm` ignore rules to root `.gitignore`.
- Replaced import-time `ChunkStore(...)` instantiation in `backend/app/api/routes/query.py` with lazy helpers (`_get_chunk_store()`, `_get_retrieval_service()`, `_get_answer_service()`) while keeping module-level attributes (`None` by default) compatible with existing test monkeypatching.
- Added `test_importing_app_does_not_create_sqlite_db_file` in `backend/tests/test_stage4_rag.py` verifying in a clean temporary working directory that importing `app.main` leaves `query.chunk_store is None` and creates no `.db` file.
- Updated `docs/TASK_TRACKER.md` to remove stale Stage 1 deferred items (`Tree-sitter parsing`, `Embeddings and vector storage`, `RAG and LLM integration`, `Database persistence`).

### Files affected

- Modified: `.gitignore`
- Modified: `backend/app/api/routes/query.py`
- Modified: `backend/tests/test_stage4_rag.py`
- Modified: `docs/TASK_TRACKER.md`
- Modified: `docs/DEVELOPMENT_LOG.md`
- Untouched: `backend/venv/app/`, `backend/requirements.txt`, Stage 2 and Stage 3 implementations and tests, and Stage 4 service modules.

### Tests and verification performed

- Ran full backend unittest suite unsandboxed (`Set-Location backend; .\venv\Scripts\python.exe -m unittest discover -s tests -v`):
  - **Result:** `Ran 50 tests in 2.943s — OK` (50/50 passed, including the new import-time SQLite DB regression test).
- Verified live ASGI routes via `httpx.ASGITransport`:
  - `GET /` → `200` (`{'message': 'Welcome to RepoMind AI', 'status': 'running'}`)
  - `GET /health` → `200` (`{'status': 'healthy', 'service': 'RepoMind AI', 'version': '0.1.0'}`)
  - `GET /openapi.json` → `200` with routes `['/', '/api/query/ask', '/api/query/search', '/api/repository/analyze', '/api/repository/index', '/api/repository/structure', '/health']`.

### Remaining blockers

- Live Gemini API verification for embeddings and grounded Q&A requires a user-supplied free-tier `GEMINI_API_KEY` (no live Gemini calls were run).
- A previously created `backend/repomind_knowledge.db` file from before this cleanup remains on disk (now ignored by `.gitignore`); it was not deleted without explicit approval.

## 2026-12-23 — Migrate Gemini Embedding Default to `gemini-embedding-001`

### What changed

- Updated default embedding model from deprecated `text-embedding-004` to `gemini-embedding-001` in `backend/app/core/config.py`, `backend/app/services/embedding_service.py`, and `backend/.env.example`.
- Expanded `test_gemini_embedding_provider_batches_and_handles_errors` in `backend/tests/test_stage4_rag.py` to assert the default model name (`gemini-embedding-001`), endpoint suffix (`/models/gemini-embedding-001:batchEmbedContents`), and per-request `model` field (`models/gemini-embedding-001`).

### Why it changed

- `text-embedding-004` returned HTTP 404 from the Gemini REST API; `gemini-embedding-001` is the currently supported model.

### Compatibility and database check

- Verified existing `batchEmbedContents` payload and response parsing (`data["embeddings"][i]["values"]`) are compatible with `gemini-embedding-001` without payload changes.
- Verified `ChunkStore` stores `embedding_dim` dynamically (`len(vec)`), unpacks float32 BLOBs by byte length, and `cosine_similarity` checks equal lengths — so `3072`-dimensional vectors are supported cleanly.
- Checked `backend/repomind_knowledge.db`: `indexed_repositories=0`, `code_chunks=0`, so no existing vectors require rebuilding.

### Tests and verification performed

- Ran full backend unittest suite unsandboxed (`Set-Location backend; .\venv\Scripts\python.exe -m unittest discover -s tests -v`): **Ran 50 tests in 2.540s — OK**.
- Ran one minimal live Gemini embedding request using configured `backend/.env` (without printing or exposing the API key):
  - `embedding_provider: gemini`, `embedding_model: gemini-embedding-001`, `api_key_present: True`
  - `status: OK`, `vectors_returned: 1`, `embedding_dim: 3072`, `sample_first_3_types: ['float', 'float', 'float']`.

## 2026-12-23 — Gemini Embedding Rate-Limit Handling & Batch Pacing

### What changed

- Added rate-limit settings in `backend/app/core/config.py`: `embedding_max_retries=3`, `embedding_retry_max_wait_seconds=65.0`, and `embedding_min_batch_interval_seconds=1.0`.
- Updated `backend/app/services/embedding_service.py`:
  - Added `EmbeddingRateLimitError` (with `retry_after_seconds` and sanitized `quota_metric`), `EmbeddingAuthenticationError` (401/403), and `EmbeddingBadRequestError` (400/404/422).
  - Added safe parsing for HTTP `Retry-After` headers and Google RPC `RetryInfo.retryDelay` / `QuotaFailure.violations[0].quotaMetric` without exposing API keys or raw response bodies.
  - Added bounded retries per batch with exponential backoff and jitter; never retries earlier than the provider's requested delay and fails fast with `EmbeddingRateLimitError` if the requested delay exceeds `embedding_retry_max_wait_seconds`.
  - Added configurable inter-batch pacing (`min_batch_interval_seconds`) between consecutive embedding batches.
  - Kept non-retryable errors (`401`, `403`, `400`, `404`, `422`, `5xx`) non-retried and distinguishable.
- Updated `backend/app/api/routes/query.py` via `_raise_embedding_http_error()` to map `EmbeddingRateLimitError` to HTTP `429` (forwarding `Retry-After` when available), `EmbeddingBadRequestError` to HTTP `400`, `EmbeddingProviderUnavailableError` to HTTP `503`, and auth/upstream errors to HTTP `502`.
- Added 4 deterministic mocked tests in `backend/tests/test_stage4_rag.py` covering `Retry-After` retry + pacing, Google `retryDelay` exceeding max wait (fail-fast + sanitized quota metric), retry exhaustion + non-retryable errors, and API HTTP `429` mapping with zero partial SQLite records.

### Tests and verification performed

- Ran full backend unittest suite unsandboxed (`Set-Location backend; .\venv\Scripts\python.exe -m unittest discover -s tests -v`):
  - **Result:** `Ran 54 tests in 4.627s — OK` (54/54 passed; no live Gemini calls made during testing).

### Remaining limitations

- Free-tier Gemini quotas may still require pacing or smaller repositories for full indexing (e.g., `fastapi/fastapi` produces 333 chunks / ~100,825 estimated tokens across 21 batches).
- Live end-to-end `POST /api/repository/index` verification on a small repository remains to be run when desired.

## 2026-12-23 — Migrate Gemini LLM Default to `gemini-3.5-flash-lite` & Live RAG Q&A Verification

### What changed

- Updated default LLM model from discontinued `gemini-2.0-flash` to `gemini-3.5-flash-lite` in `backend/app/core/config.py`, `backend/app/services/answer_service.py`, and `backend/.env.example`.
- Updated `test_gemini_llm_provider_success_and_error` in `backend/tests/test_stage4_rag.py` to verify default `gemini-3.5-flash-lite`, endpoint `/models/gemini-3.5-flash-lite:generateContent`, and `x-goog-api-key` header.
- Preserved `embedding_model` (`gemini-embedding-001`), `LLMProvider` protocol, `<evidence>` prompt-injection rules, citation extraction, response schemas, and safe error handling.

### Why `gemini-3.5-flash-lite` was selected

- `GET /v1beta/models` confirmed `gemini-2.0-flash` is no longer available.
- Live probe of `gemini-2.5-flash-lite` returned HTTP `404` stating it is no longer available to new users and explicitly recommending `gemini-3.5-flash-lite`.
- Both `gemini-3.1-flash-lite` and `gemini-3.5-flash-lite` returned HTTP `200` on `:generateContent`.

### Tests and verification performed

- Ran full backend unittest suite unsandboxed (`Set-Location backend; .\venv\Scripts\python.exe -m unittest discover -s tests -v`):
  - **Result:** `Ran 54 tests in 4.799s — OK`.
- Minimal live Gemini generation test (`gemini-3.5-flash-lite`, `Reply OK`, API key never printed): HTTP `200`, reply `'OK'`.
- Live `POST /api/query/ask` via `httpx.ASGITransport` against already indexed `psf/requests` (`commit_sha=76dfda3dbbe33933fa68700320ad889a3b97aa6a`, `109` chunks):
  - HTTP `200`, `grounded=True`, `insufficient_evidence=False`, `model="gemini-3.5-flash-lite"`, `chunks_used=3`
  - Citations: `[('README.md', 1, 29), ('.github/ISSUE_TEMPLATE.md', 11, 17), ('NOTICE', 1, 2)]`
  - Answer cited `[README.md:9-25]` accurately describing Requests.

## 2026-12-23 — Stage 5: Advanced Repository Intelligence

### What changed

- **Configuration (`backend/app/core/config.py`):** Added opt-in Stage 5 defaults: `retrieval_expand_dependencies=False`, `retrieval_symbol_aware=False`, `retrieval_expand_context=False`, `retrieval_max_dependency_hops=1`, `retrieval_max_expanded_chunks=4`, `retrieval_dependency_score_decay=0.75`, `retrieval_symbol_match_boost=0.15`, `retrieval_max_context_chars=12000`.
- **Models (`backend/app/models/code_chunk.py`):** Extended `SearchFilters` (`symbol_name`), `SearchResult` (`retrieval_source`, `relation_type`, `related_to_path`, `hop_distance`), `SearchResponse` (`expanded_chunks`, `matched_symbols`), `Citation` (provenance fields), and `IndexRepositoryResponse` (`dependencies_indexed`, `references_indexed`) additively. Added `SnapshotInfo`, `SnapshotsResponse`, `PersistedDependencyEdge`, `RepositoryDependenciesResponse`, `SymbolChangeSummary`, `FileChangeSummary`, `ImpactedFile`, and `CommitComparisonResponse`.
- **Persistence (`backend/app/repositories/chunk_store.py`):** Added additive SQLite tables `file_dependencies` and `symbol_references` (with `(repository, commit_sha)` indexes) persisted atomically and idempotently during `upsert_repository_chunks()`. Added read helpers: `list_snapshots()`, `snapshot_exists()`, `get_dependencies()`, `get_chunks_for_file()`, `get_parent_chunk()`, `get_chunks_by_chunk_ids()`, `get_symbol_matches()`, and `get_snapshot_file_inventory()`.
- **Dependency graph (`backend/app/services/dependency_graph.py`):** Implemented cycle-safe BFS traversal (`outgoing_dependencies`, `incoming_dependents`, `expand_seed_files`) over internal persisted edges with hop/neighbor caps.
- **Commit comparison & impact analysis (`backend/app/services/commit_diff_service.py`):** Implemented `CommitDiffService.compare_snapshots()` comparing two indexed commits to report `added_files`, `removed_files`, `modified_files` (with symbol-level diffs and line ranges), `unchanged_files`, and `impacted_files` via incoming dependency edges, without modifying or mixing commit snapshots.
- **Retrieval & RAG (`backend/app/services/retrieval_service.py`, `backend/app/services/answer_service.py`):**
  - Added `extract_query_symbols()` and symbol-aware boosting/matching.
  - Added parent-symbol and adjacent-line context expansion.
  - Added commit-isolated dependency-aware expansion preferring chunks matching imported `items`.
  - Enforced deduplication by `chunk_id`, `max_expanded_chunks`, and `max_context_chars` budgets.
  - Updated `AnswerService` evidence headers with relation provenance (`source=...`, `relation=... via ...`), context char capping, cross-file reasoning rule in `GROUNDED_SYSTEM_PROMPT`, and citation provenance propagation.
- **API routes (`backend/app/api/routes/query.py`):**
  - Persists `analysis.dependencies` and `symbol_references` during `POST /api/repository/index`.
  - Added optional Stage 5 flags on `POST /api/query/search` and `POST /api/query/ask`.
  - Added `GET /api/repository/snapshots`, `GET /api/repository/dependencies`, and `POST /api/repository/compare`.
- **Tests (`backend/tests/test_stage5_intelligence.py`):** Added 4 comprehensive deterministic unit/ASGI tests covering `DependencyGraph`, dependency/symbol/context expansion with commit isolation, commit comparison + impact analysis, and all Stage 5 API endpoints.

### Files affected

- Created: `backend/app/services/dependency_graph.py`
- Created: `backend/app/services/commit_diff_service.py`
- Created: `backend/tests/test_stage5_intelligence.py`
- Modified: `backend/app/core/config.py`
- Modified: `backend/app/models/code_chunk.py`
- Modified: `backend/app/repositories/chunk_store.py`
- Modified: `backend/app/services/retrieval_service.py`
- Modified: `backend/app/services/answer_service.py`
- Modified: `backend/app/api/routes/query.py`
- Updated: `docs/DEVELOPMENT_LOG.md`, `docs/ARCHITECTURE_DECISIONS.md`, `docs/TASK_TRACKER.md`
- Untouched: `backend/venv/app/`, `backend/requirements.txt`, Stage 2 and Stage 3 services, existing `backend/repomind_knowledge.db` rows.

### Tests and verification performed

- Ran complete backend unittest suite unsandboxed (`Set-Location backend; .\venv\Scripts\python.exe -m unittest discover -s tests -v`):
  - **Result:** `Ran 58 tests in 6.767s — OK` (54 existing Stage 1–4 tests + 4 new Stage 5 test suites).
- No live Gemini API calls were executed for Stage 5 (all new tests used deterministic mocked providers and temporary SQLite DBs).

### Known limitations and remaining work

- Previously indexed snapshots (such as `psf/requests` indexed before Stage 5) do not have rows in `file_dependencies` / `symbol_references` until re-indexed; retrieval degrades gracefully to semantic search when no edges exist.
- Symbol-level commit diffing operates on chunk-captured symbols from indexed snapshots rather than full line-by-line unified diffs.
- `frontend/` remains reserved for future UI implementation.

## 2026-12-23 — Final Stage 5 End-to-End Validation

### Real Python repository audit (`psf/requests`)

- **Existing DB snapshot check (read-only):** `('psf/requests', '76dfda3dbbe33933fa68700320ad889a3b97aa6a', 109 chunks)`, `file_dependencies=5`.
- **Finding 1 — Default `MAX_FILES=30` collection cap (file collection, not parser):** Default `ingest_repository('psf', 'requests')` collected 30 shallow root/docs/`.github` files (only 2 Python files: `setup.py`, `docs/conf.py`), yielding `0` symbols, `5` imports, `0` internal dependencies (`docs/conf.py`'s `import requests` was classified `external` because `src/requests/` was not collected).
- **Finding 2 — Real `src/requests/*.py` package audit (19 files):** Running `CodeIntelligenceService` directly on the 19 `src/requests/*.py` files extracted **`320` symbols**, **`214` imports**, **`83` internal dependencies**, **`131` external dependencies**, and **`0` unresolved dependencies**.
- **Finding 3 — Python `src/`-layout module resolution bug (fixed):** `DependencyAnalyzer._resolve_python()` checked only `{mod_path}.py` and `{mod_path}/__init__.py` for absolute imports, missing standard PEP 517 `src/{mod_path}.py` and `src/{mod_path}/__init__.py` packages (e.g., `docs/conf.py` importing `requests` when `src/requests/` is ingested).

### Fix and regression test

- **Modified `backend/app/services/dependency_analyzer.py`:** Extended `_resolve_python()` fallback candidates to include `src/{mod_path}.py` and `src/{mod_path}/__init__.py` after repo-root candidates.
- **Modified `backend/tests/test_stage5_intelligence.py`:** Added `test_python_src_layout_absolute_import_resolution` verifying `docs/conf.py` → `src/requests/__init__.py` and `src/requests/sessions.py` plus relative `.sessions` resolution.

### Verification performed

- Ran full backend unittest suite unsandboxed (`Set-Location backend; .\venv\Scripts\python.exe -m unittest discover -s tests -v`):
  - **Result:** `Ran 59 tests in 5.525s — OK` (58 prior + 1 new `src/`-layout regression test).
- Verified existing SQLite snapshot unchanged (`('psf/requests', '76dfda3dbbe33933fa68700320ad889a3b97aa6a', 109)`, `deps_count=5`).
- Zero live Gemini API calls made during this validation.

### Remaining limitations

- Default `MAX_FILES=30` with shallow priority sorting can miss core `src/` packages on medium/large repositories; refining candidate prioritization (e.g., capping manifests/READMEs or raising configurable `MAX_FILES`) is the top quality improvement before/alongside frontend work.
- `src/requests/__init__.py` emitted one self-import edge (`'.' -> src/requests/__init__.py`); harmless because `DependencyGraph` skips self-loops (`source_path == resolved_path`).
- Backend is **ready for frontend development** against the stable 10-route FastAPI contract.

## 2026-12-23 — Stage 6.1: Frontend Foundation & Homepage

### What changed

- Scaffolded `frontend/` with Vite 6, React 19 (JavaScript/JSX), Tailwind CSS 4 (`@tailwindcss/vite`), React Router 7, Lucide React, and `react-i18next` / `i18next`.
- Added minimal warm-white design system in `frontend/src/styles/index.css` (`#FAFAF9` canvas, `#111110` ink, `#2563EB` accent, `#E7E5E4` borders, `prefers-reduced-motion` support).
- Added English (`frontend/src/i18n/locales/en.json`) and natural Japanese (`frontend/src/i18n/locales/ja.json`) translation dictionaries with `localStorage` persistence (`repomind_lang`) and zero runtime translation APIs.
- Implemented reusable components:
  - `Logo.jsx` (pure SVG geometric mark)
  - `LanguageSwitcher.jsx` (EN / 日本語 toggle without page reload)
  - `NetworkVisual.jsx` (deterministic abstract dotted particle/dependency network SVG with restrained blue highlights)
  - `Navbar.jsx` (sticky navigation, section scroll links, Docs route, language switcher, CTA, responsive mobile drawer)
  - `Footer.jsx` (branding, configurable GitHub link placeholder via `VITE_GITHUB_URL`, docs link, language switcher, minimal copyright)
- Implemented homepage sections and pages:
  - `HeroSection.jsx` (eyebrow, headline, subtitle, GitHub URL input + client-side validation mirroring backend rules, no fake API calls)
  - `HowItWorksSection.jsx` (4 steps: Ingest, Understand, Retrieve, Explain)
  - `FeaturesSection.jsx` (8 actual implemented backend capabilities)
  - `HomePage.jsx` and `DocsPage.jsx` (API route overview with optional `VITE_API_DOCS_URL` link)
- Added `frontend/src/services/urlValidator.js` and `frontend/src/config/links.js`.

### Files affected

- Created under `frontend/`: `package.json`, `package-lock.json`, `vite.config.js`, `index.html`, `src/main.jsx`, `src/App.jsx`, `src/styles/index.css`, `src/config/links.js`, `src/i18n/index.js`, `src/i18n/locales/en.json`, `src/i18n/locales/ja.json`, `src/services/urlValidator.js`, `src/components/Logo.jsx`, `src/components/LanguageSwitcher.jsx`, `src/components/NetworkVisual.jsx`, `src/components/Navbar.jsx`, `src/components/Footer.jsx`, `src/sections/HeroSection.jsx`, `src/sections/HowItWorksSection.jsx`, `src/sections/FeaturesSection.jsx`, `src/pages/HomePage.jsx`, `src/pages/DocsPage.jsx`.
- Updated: `docs/DEVELOPMENT_LOG.md`, `docs/TASK_TRACKER.md`.
- Untouched: all `backend/` code, `backend/venv/app/`, and `backend/repomind_knowledge.db`.

### Tests and verification performed

- `npm install` in `frontend/` (Node `v22.22.3`, npm `10.9.8`): succeeded (`audited 96 packages in 5s`).
- `npm run build` in `frontend/`: **succeeded in 5.36s** (`dist/index.html 0.71 kB`, `dist/assets/index-CP8jIick.css 18.13 kB`, `dist/assets/index-hdjo72xi.js 346.99 kB`, 1646 modules transformed).
- Node check of `validateGitHubRepoUrl`:
  - `https://github.com/psf/requests` → `{ valid: true, repo: 'psf/requests' }`
  - `https://gitlab.com/a/b` → `{ valid: false, repo: null }`
  - `https://github.com/a/.git` → `{ valid: false, repo: null }`
- Sandboxed Vite dev server HTTP probe failed with `Unable to connect to the remote server` (sandbox loopback restriction); live browser visual verification has not yet been performed.

### Remaining limitations

- Hero form performs client-side URL validation only; live backend integration and repository dashboard belong to Stage 6.2.
- External GitHub/Swagger links use `VITE_GITHUB_URL` / `VITE_API_DOCS_URL` placeholders until configured.


## 2026-12-23 — Stage 6.2: Repository Dashboard & Backend Integration

### What changed

- **Removed frontend Documentation page & links:** Deleted `frontend/src/pages/DocsPage.jsx`, removed `/docs` route from `App.jsx`, removed Documentation links from `Navbar.jsx` and `Footer.jsx`, removed `apiDocsUrl` from `links.js`, and removed `docs` / `nav.documentation` / `footer.documentation` keys from `en.json` and `ja.json`. Backend Swagger/OpenAPI remains untouched.
- **API proxy & centralized client:**
  - Updated `frontend/vite.config.js` to proxy `/api` and `/health` to `VITE_BACKEND_PROXY_TARGET` (default `http://127.0.0.1:8000`) so local development needs zero backend CORS changes.
  - Added `frontend/.env.example` documenting `VITE_API_BASE_URL` and `VITE_GITHUB_URL`.
  - Added `frontend/src/services/apiClient.js` integrating all 6 backend endpoints (`POST /api/repository/index`, `GET /api/repository/snapshots`, `GET /api/repository/dependencies`, `POST /api/query/search`, `POST /api/query/ask`, `POST /api/repository/compare`) with `ApiError` handling (`429` + `Retry-After`, `422` structured detail, `503`, network errors).
  - Added `frontend/src/services/formatters.js` (`buildGitHubFileUrl`, `shortSha`).
- **Live indexing in Hero:** Updated `HeroSection.jsx` to validate the GitHub URL, call `POST /api/repository/index`, prevent duplicate submissions with a loading state, display real API errors (including `Retry-After`), and navigate to `/workspace/:owner/:repo?commit=<sha>` on success.
- **Repository Workspace (`WorkspacePage.jsx` + 5 modular tabs):**
  - Header with owner/name, GitHub link, commit selector from `GET /api/repository/snapshots`, indexing status badge, and last indexed timestamp.
  - `OverviewTab.jsx`, `SearchTab.jsx`, `AskTab.jsx`, `DependenciesTab.jsx`, and `CompareTab.jsx`.
- **i18n:** Updated `frontend/src/i18n/locales/en.json` and `ja.json` with complete parity (`159` keys each).

### Files affected

- Created: `frontend/.env.example`, `frontend/src/services/apiClient.js`, `frontend/src/services/formatters.js`, `frontend/src/pages/WorkspacePage.jsx`, `frontend/src/components/workspace/OverviewTab.jsx`, `frontend/src/components/workspace/SearchTab.jsx`, `frontend/src/components/workspace/AskTab.jsx`, `frontend/src/components/workspace/DependenciesTab.jsx`, `frontend/src/components/workspace/CompareTab.jsx`.
- Modified: `frontend/vite.config.js`, `frontend/src/config/links.js`, `frontend/src/App.jsx`, `frontend/src/components/Navbar.jsx`, `frontend/src/components/Footer.jsx`, `frontend/src/sections/HeroSection.jsx`, `frontend/src/i18n/locales/en.json`, `frontend/src/i18n/locales/ja.json`, `docs/DEVELOPMENT_LOG.md`, `docs/TASK_TRACKER.md`.
- Deleted: `frontend/src/pages/DocsPage.jsx`.
- Untouched: all `backend/` files, `backend/venv/app/`, and `backend/repomind_knowledge.db`.

### Tests and verification performed

- `npm run build` in `frontend/`: **succeeded in 5.21s** (`1653` modules transformed; `dist/assets/index-Crr_3Kqc.css 21.92 kB`, `dist/assets/index-B6eET17p.js 389.39 kB`).
- Deterministic Node test script verified: all 6 API client endpoints, `ApiError` handling (`429` + `Retry-After`, `422` structured detail, network error `status=0`), formatters, EN/JA key parity (`159` keys each), and removal of all `docs` keys.
- Backend was not modified (unittest suite remains `59/59` passing from Stage 5 validation).

### Remaining work & manual verification

- Live end-to-end browser verification against running FastAPI (`127.0.0.1:8000`) and Vite (`localhost:5173`) across indexing, search, Q&A, dependencies, commit comparison, EN/JA switching, and responsive layouts.

## 2026-12-23 — Commit-Specific Indexing & Commit Comparison Snapshot Selection

### Root cause

- `POST /api/repository/index` (`IndexRepositoryRequest`) and `GitHubService.ingest_repository()` only resolved the repository's `default_branch` HEAD commit; there was no way to pass an optional `commit_sha` to index an older commit.
- Consequently, `GET /api/repository/snapshots` returned only one snapshot (HEAD), and `CompareTab.jsx` initialized both Base Commit and Target Commit to `snapshots[0].commit_sha` without preventing identical-commit selection.

### What changed

- **Backend (`backend/app/services/github_service.py`, `backend/app/api/routes/query.py`):**
  - Added `GitHubService.resolve_commit(owner, repo, commit_sha)` validating 7–40 hex SHAs and resolving via `GET /repos/{owner}/{repo}/commits/{sha}` to `(resolved_sha, tree_sha)`.
  - Updated `GitHubService.ingest_repository(owner, repo, *, commit_sha=None)` to fetch the exact tree and raw files for the specified commit when provided, preserving default-branch HEAD behavior when omitted.
  - Added optional `commit_sha: str | None = Field(default=None, min_length=7, max_length=40)` to `IndexRepositoryRequest` in `query.py`.
- **Frontend (`frontend/src/services/apiClient.js`, `WorkspacePage.jsx`, `CompareTab.jsx`, `en.json`, `ja.json`):**
  - Updated `indexRepository(url, commitShaOrOptions, maybeOptions)` to pass optional `commit_sha`.
  - Added `refreshSnapshots` in `WorkspacePage.jsx` so indexing another commit in `CompareTab` refreshes the workspace snapshot list immediately.
  - Updated `CompareTab.jsx` with an "Index another commit" form, snapshot metadata labels (`shortSha (N chunks, M deps) · date`), independent Base/Target selection preventing identical commits, clear 1-snapshot guidance, and zero fabricated options.
  - Updated `en.json` and `ja.json` (`168` keys each with full parity).
- **Tests (`backend/tests/test_stage5_intelligence.py`):**
  - Added `test_index_specific_older_commit_preserves_existing_and_compares` verifying HEAD indexing, older short-SHA resolution, idempotent re-indexing, invalid/missing SHA errors (`400`/`404`), dual-snapshot listing, and commit comparison with `modified_files` and `impacted_files`.

### Verification performed

- Backend unittest suite (`Set-Location backend; .\venv\Scripts\python.exe -m unittest discover -s tests -v`): **Ran 60 tests in 5.581s — OK**.
- Frontend build (`npm run build`): **succeeded in 5.56s** (`1653` modules; `dist/assets/index-jCpxdK4G.js 394.30 kB`).
- Frontend Node checks: `FRONTEND_CHECKS_OK keys=168` (verified `indexRepository` with/without `commit_sha`, `compareCommits`, and EN/JA key parity).
- Existing SQLite database and snapshots were preserved untouched.

## 2026-12-23 — V1 Repository Overview Redesign

### What changed

- **Removed Commit Comparison from V1 UI (deferred to V2):**
  - Deleted `frontend/src/components/workspace/CompareTab.jsx`.
  - Removed `compare` tab from `frontend/src/pages/WorkspacePage.jsx` so V1 workspace navigation has ONLY: `Overview`, `Code Search`, `Ask Repository`, and `Dependencies`.
  - Removed `compareCommits` from `frontend/src/services/apiClient.js`.
  - Removed `commitComparison` and `impactAnalysis` cards from `frontend/src/sections/FeaturesSection.jsx` and `workspace.compare` / comparison keys from `en.json` and `ja.json`.
  - Preserved all backend V2 comparison endpoints (`POST /api/repository/compare`), `CommitDiffService`, SQLite tables, and backend tests untouched.
- **Redesigned `OverviewTab.jsx` into a Repository Intelligence Dashboard:**
  - **Repository at a Glance:** Computes real key directories, most-connected internal modules (incoming/outgoing edge counts with GitHub file links), and top external packages directly from `GET /api/repository/dependencies` — with honest empty states when no edges exist and an explicit note that full non-dependency file-tree/language breakdown is not yet exposed by the snapshot API.
  - **Grounded Repository Insights:** Opt-in "Generate Summary" action using the existing grounded RAG pipeline (`POST /api/query/ask`) with groundedness badge, model name, and clickable file/line citations (never ungrounded or fabricated).
  - **Snapshot Details:** Moved technical metadata (`Commit SHA`, `Tree SHA`, `Embedding model`, `Indexed at`, and diagnostic counts) into a compact collapsible `<details>` block.

### Tests and verification performed

- `npm run build` in `frontend/`: **succeeded in 5.45s** (`1652` modules; `dist/assets/index-BcK0lmj1.js 394.67 kB`).
- Node verification script: `V1_CHECKS_OK keys=151` (verified EN/JA parity, `workspace.tabs` contains only `overview`, `search`, `ask`, `dependencies`, and `workspace.compare` / `docs` / `commitComparison` / `impactAnalysis` are absent).
- `Select-String` across `frontend/src` confirmed zero references to `CompareTab`, `compareCommits`, or `/docs`.
- Backend was untouched (remains `60/60` passing).

## 2026-12-23 — Stage 6.3: Frontend QA Audit (Read-Only)

### Checks executed

- `npm run build` in `frontend/`: **passed in 5.94s** (`1652` modules; `dist/assets/index-DQpDQaU3.css 22.07 kB`, `dist/assets/index-D80APEr5.js 394.68 kB`).
- EN/JA translation parity script: **passed** (`I18N_PARITY_OK keys=151`).
- Static audit of `frontend/src/` against `backend/app/api/routes/query.py`, `backend/app/models/code_chunk.py`, and `backend/app/main.py`.
- Live browser rendering and console-error inspection were **not** executed in this audit.

### Key findings (prioritized)

- **Medium:** `backend/app/main.py` has no `CORSMiddleware`, so setting `VITE_API_BASE_URL` to a separate origin will fail browser CORS preflight (Vite `/api` proxy works without it in local dev).
- **Medium:** `OverviewTab.jsx` (`insight`, `insightError`), `SearchTab.jsx` (`response`, `error`), and `AskTab.jsx` (`response`, `error`) do not reset state when `commitSha` or `repository` changes.
- **Low:** `SearchTab.jsx` and `AskTab.jsx` pass `Number(topK)` directly; clearing the number input or entering `<1` / `>20` triggers backend `422` validation error instead of clamping/disabling submit.
- **Low:** `apiClient.js` `requestJson()` has no `AbortController` timeout.
- **Low:** `OverviewTab.jsx` renders `href={ghUrl || '#'}` on grounded insight citations instead of omitting the link when `ghUrl` is null, and `<summary>` hides the disclosure marker (`list-none`) without a visual chevron.
- **Low:** `App.jsx` wildcard route renders `<HomePage />` at invalid paths instead of `<Navigate to="/" replace />`.

## 2026-12-23 — Stage 6.4: Frontend QA Fixes

### What changed

- **Backend CORS (`backend/app/core/config.py`, `backend/app/main.py`, `backend/.env.example`, `backend/tests/test_stage2_1.py`):**
  - Added `cors_allowed_origins` (`["http://localhost:5173", "http://127.0.0.1:5173"]` by default) to `Settings` and configured `CORSMiddleware` (`allow_credentials=False`, `allow_methods=["GET", "POST", "OPTIONS"]`, `allow_headers=["Content-Type", "Accept"]`). Preserved Vite `/api` proxy.
  - Added `TestCORSConfiguration` verifying permitted origin (`http://localhost:5173`) and unpermitted origin (`https://evil.example.com`).
- **Workspace stale-state reset (`WorkspacePage.jsx`, `OverviewTab.jsx`, `SearchTab.jsx`, `AskTab.jsx`):**
  - Keyed workspace tabs by `${repository}:${activeCommitSha}` and added `useEffect` resets on `(repository, commitSha)` so switching commits or repositories clears stale insights, search results, and Q&A answers immediately.
- **`topK` clamping (`formatters.js`, `SearchTab.jsx`, `AskTab.jsx`):**
  - Added `clampTopK(value, fallback=5)` clamping to `1..20` on blur and before submit.
- **Request timeouts (`apiClient.js`):**
  - Added `AbortController` timeout support (`30000` ms default, `180000` ms for `indexRepository`), throwing `ApiError(..., { status: 408 })` on abort.
- **Overview UX & routing polish (`OverviewTab.jsx`, `App.jsx`):**
  - Conditionally render grounded insight citation links only when `ghUrl` is truthy (no `href="#"`).
  - Added animated `ChevronDown` indicator to Snapshot Details `<summary>`.
  - Updated `App.jsx` wildcard route to `<Navigate to="/" replace />`.

### Tests and verification performed

- Backend unittest suite (`Set-Location backend; .\venv\Scripts\python.exe -m unittest discover -s tests -v`, unsandboxed): **Ran 61 tests in 5.624s — OK**.
- Frontend production build (`npm run build`): **succeeded in 5.44s** (`1652` modules; `dist/assets/index-B7Q_dQ9T.css 22.39 kB`, `dist/assets/index-Bs33kaja.js 396.74 kB`).
- Frontend Node verification script verified `clampTopK`, `AbortController` timeout (`status=408`), network error (`status=0`), `indexRepository` `AbortSignal`, `buildGitHubFileUrl` null safety, and EN/JA parity (`151` keys).

## 2026-12-23 — Stage 6.5: Live Browser QA & Proxy Verification

### Browser QA status (blocked on Chrome remote debugging)

- Attempted live browser QA via the `browser` subagent against `http://127.0.0.1:5173/`.
- Chrome DevTools MCP could not connect: `Could not find DevToolsActivePort for chrome at C:\Users\KIIT\AppData\Local\Google\Chrome\User Data\DevToolsActivePort` (`ENOENT`).
- Visual screenshots, DOM responsive checks, and browser console inspection remain pending until Chrome remote debugging is enabled (`chrome://inspect/#remote-debugging`).

### Live Vite-to-FastAPI proxy verification (executed)

- Verified live Vite dev server (`http://127.0.0.1:5173`) proxying to running FastAPI backend (`http://127.0.0.1:8000`) against existing `psf/requests` (`76dfda3dbbe33933fa68700320ad889a3b97aa6a`):
  - `GET /` → HTTP `200` (`868` bytes)
  - `GET /health` → HTTP `200` (`62` bytes)
  - `GET /api/repository/snapshots?repository=psf/requests` → HTTP `200` (`304` bytes)
  - `GET /api/repository/dependencies` → HTTP `200` (`total_dependencies=5`)
  - `POST /api/query/search` → HTTP `200` (`2` results)
  - `POST /api/query/ask` → HTTP `200` (`grounded=True`, `2` citations)
- Stopped the temporary Vite dev server after verification. No code changes were needed.

## 2026-12-23 — Stages 6.5, 6.6 & 6.7: V1 Pre-Deployment Hardening

### What changed

- **Stage 6.5 — Basic API rate limiting (`backend/app/core/rate_limit.py`, `backend/app/core/config.py`, `backend/app/main.py`):**
  - Added thread-safe in-memory `SlidingWindowRateLimiter`, `resolve_client_ip()`, and `RateLimitMiddleware` (zero new dependencies).
  - Defaults (per minute per IP): `/api/repository/index=3`, `/api/query/ask=10`, `/api/query/search=20`, `/api/repository/analyze=5`, `/api/repository/structure=5`.
  - Returns HTTP `429` with `Retry-After` header.
  - Ignores `X-Forwarded-For` unless `TRUST_PROXY_HEADERS=true` and the direct client IP is in `TRUSTED_PROXY_IPS`.
  - Mounted `RateLimitMiddleware` before `CORSMiddleware` so `429` responses retain CORS headers.
- **Stage 6.6 — SQLite reliability & storage protection (`backend/app/repositories/chunk_store.py`, `backend/app/api/routes/query.py`):**
  - Enabled `PRAGMA journal_mode = WAL` and configurable `PRAGMA busy_timeout` (`SQLITE_BUSY_TIMEOUT_MS=5000`).
  - Added `count_snapshots()` and configurable `MAX_INDEXED_SNAPSHOTS=25` cap checked before embedding generation. Rejects new snapshots with HTTP `507` while allowing idempotent re-indexing of existing snapshots.
- **Stage 6.7 — Production deployment configuration (`backend/.env.example`, `backend/DEPLOYMENT.md`):**
  - Documented required/optional env vars, explicit non-wildcard `CORS_ALLOWED_ORIGINS`, HTTPS termination, single Uvicorn worker (`--workers 1`), and reverse-proxy request-body limits. Swagger/ReDoc kept enabled.
- **Tests (`backend/tests/test_stage6_hardening.py` + limiter resets in existing ASGI tests):**
  - Added 7 new tests for sliding-window rate limiting, spoofed `X-Forwarded-For` blocking, trusted-proxy handling, WAL mode/`busy_timeout`, concurrent reads/writes, storage cap (`507` + re-index allowed), and production CORS.

### Verification performed

- Backend unittest suite (`Set-Location backend; .\venv\Scripts\python.exe -m unittest discover -s tests -v`, unsandboxed): **Ran 68 tests in 7.075s — OK**.
- Frontend production build (`Set-Location frontend; npm run build`): **succeeded in 5.81s** (`1652` modules; `dist/assets/index-B7Q_dQ9T.css 22.39 kB`, `dist/assets/index-Bs33kaja.js 396.74 kB`).
- Existing SQLite database snapshots verified preserved intact (`psf/requests`, `aastha-shanker/SignalScope`, `AbhitanshShahi/portfolio-v2`).

## 2026-12-23 — Stage 6.8: Database Storage Audit & V1 Simplification

### Schema audit (no destructive changes)

Live SQLite database (`backend/repomind_knowledge.db`) contains 4 application tables:
- `indexed_repositories` (`3` rows): `(repository, commit_sha)` PK, `tree_sha`, `embedding_model`, `chunk_count`, `indexed_at`.
- `code_chunks` (`273` rows): chunks, symbol metadata, 1-based line ranges, and float32 `embedding_blob` vectors.
- `file_dependencies` (`99` rows): internal/external/unresolved import edges per `(repository, commit_sha)`.
- `symbol_references` (`667` rows): import/call references per `(repository, commit_sha)`, counted in `GET /api/repository/snapshots` (`reference_count`).

No redundant GitHub URLs or links are stored in SQLite; all links are constructed dynamically from `repository` (`owner/name`), `commit_sha`, and `file_path`.

### What changed

- Added `snapshot_retention_days: int = 7` to `backend/app/core/config.py` and documented `SNAPSHOT_RETENTION_DAYS=7` in `backend/.env.example`.
- Added `DeleteSnapshotResponse` to `backend/app/models/code_chunk.py`.
- Added transactional cascading `delete_snapshot(repository, commit_sha)` and `cleanup_expired_snapshots(retention_days)` (plus shared `_delete_snapshot_tx` helper) to `backend/app/repositories/chunk_store.py`.
- Wired lightweight `cleanup_expired_snapshots()` into `POST /api/repository/index` before checking `max_indexed_snapshots` (no background scheduler required), and added `DELETE /api/repository/snapshot?repository=<owner/repo>&commit_sha=<sha>` in `backend/app/api/routes/query.py`.
- Added 2 regression tests in `backend/tests/test_stage6_hardening.py` covering manual deletion + cascading cleanup + isolation + re-indexing, and 7-day expiry cleanup (`retention_days=0` disables expiry).

### Verification performed

- Backend unittest suite: **Ran 70 tests in 7.128s — OK**.
- Frontend production build (`npm run build`): **succeeded in 5.93s** (`1652` modules; `dist/assets/index-Bs33kaja.js 396.74 kB`).
- Existing live SQLite snapshots preserved untouched: `psf/requests` (`109` chunks), `aastha-shanker/SignalScope` (`83` chunks), `AbhitanshShahi/portfolio-v2` (`81` chunks); exact counts: `indexed_repositories=3`, `code_chunks=273`, `file_dependencies=99`, `symbol_references=667`.

## 2026-12-23 — Legacy `backend/venv/app/` Cleanup

### Rationale

`backend/app/` has been the canonical application source since Stage 1. The legacy copy under `backend/venv/app/` contained only the old pre-Stage-2 prototype files (and an empty `requirements.txt`), risking accidental edits or confusion in IDE tabs.

### Verification before deletion

- Inspected `backend/venv/`: standard venv items (`Include`, `Lib`, `Scripts`, `pyvenv.cfg`) plus manually added `app/`.
- Confirmed `backend/requirements.txt` (`1042` bytes) is authoritative; `backend/venv/app/requirements.txt` was `0` bytes.
- Searched `backend/app/`, `backend/tests/`, and `frontend/src/`: **0** references to `venv/app` (only historical doc notes remain in `AGENTS.md` and `docs/`).
- Verified `backend/venv/Scripts/python.exe` (Python `3.11.9`) imports `app.main` from `backend/app/main.py`.
- Ran complete backend test suite prior to removal: **`Ran 70 tests in 6.801s — OK`**.

### Cleanup performed

- Deleted ONLY `backend/venv/app/` (12 source files plus `__pycache__`).
- Retained `backend/venv/Include`, `backend/venv/Lib`, `backend/venv/Scripts`, and `backend/venv/pyvenv.cfg` untouched.
- Post-deletion check confirmed `Test-Path backend\venv\app` → `False` and `app.main` still imports cleanly from `backend/app/main.py`.

## 2026-12-23 — Stage 6.9: SQLite to Neon PostgreSQL Migration

### What changed

- **Driver & dependencies (`backend/requirements.txt`):** Added `psycopg==3.3.11`, `psycopg-binary==3.3.11`, `psycopg-pool==3.3.4`, and `tzdata==2026.6`. No ORMs, pgvector, Redis, or extra infrastructure introduced.
- **Configuration (`backend/app/core/config.py`, `backend/.env.example`, `backend/DEPLOYMENT.md`):** Added `database_url`, `direct_url`, `db_pool_min_size=1`, and `db_pool_max_size=4`. Preserved existing local `snapshot_retention_days=0`.
- **PostgreSQL store (`backend/app/repositories/postgres_chunk_store.py`):** Implemented `PostgresChunkStore` matching the exact `ChunkStore` interface, using `psycopg_pool.ConnectionPool` (`prepare_threshold=None` for Neon PgBouncer pooling), `dict_row`, float32 `BYTEA` embeddings, composite `(repository, commit_sha)` foreign keys with `ON DELETE CASCADE`, and all 7 indexes.
- **Lazy backend selection (`backend/app/api/routes/query.py`):** Updated `_get_chunk_store()` to return `PostgresChunkStore` when `DATABASE_URL` is configured, otherwise falling back to local SQLite `ChunkStore`.
- **Migration utility (`backend/scripts/migrate_sqlite_to_postgres.py`):** Created an idempotent, repeatable SQLite-to-Neon migration script reading SQLite strictly read-only (`?mode=ro`), connecting to Neon via `DIRECT_URL` (fallback `DATABASE_URL`), and verifying row counts, vector dimensions, blob sizes, and foreign-key integrity.

### Tests and verification performed

- **Live migration (`backend/scripts/migrate_sqlite_to_postgres.py`):** Exit `0` (39s).
  - SQLite source (read-only backup preserved untouched): `repos=4`, `chunks=453`, `deps=140`, `refs=872`.
  - PostgreSQL target: `indexed_repositories=4`, `code_chunks=453`, `file_dependencies=140`, `symbol_references=872`.
  - Integrity checks: `4` distinct snapshots, `dims=[3072]`, `blob_bytes=[12288]`, `orphans=0` (`MIGRATION_AND_INTEGRITY_VERIFIED`).
- **Live Neon parity & CRUD verification:** Exit `0` (23s).
  - `SNAPSHOT_PARITY_OK: 4`
  - `SEARCH_EQUIVALENCE_OK: searched=109 top_id=5194e47f6f8a top_score=1.000000` (on `psf/requests` stored vector)
  - `DEPENDENCY_PARITY_OK: 5`
  - `POSTGRES_CRUD_CASCADE_OK: live_snapshots=4` (temp snapshot upsert/re-index/cascading delete cleaned up)
- **Backend regression suite (`unittest discover -s tests -q`):** Exit `0` — `Ran 70 tests in 8.591s — OK`.
- **Frontend production build (`npm run build`):** Exit `0` (6.64s) — `1652` modules; `dist/assets/index-B7Q_dQ9T.css 22.39 kB`, `dist/assets/index-Bs33kaja.js 396.74 kB`.

### Remaining work

- No `vercel.json` or serverless entrypoint wrapper exists yet (deferred until deployment).
- In-memory rate limits remain per-instance on serverless deployments.
- `backend/repomind_knowledge.db` remains untouched locally as a backup.
