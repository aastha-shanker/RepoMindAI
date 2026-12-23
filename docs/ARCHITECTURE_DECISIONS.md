# Architecture Decision Records

## ADR-001: Keep application source outside the virtual environment

- Status: Accepted
- Date: 2026-12-22

### Decision

The canonical application source location is `backend/app`. `backend/venv` remains only the local Python 3.11.9 environment and its installed dependencies.

### Context

The existing application was located at `backend/venv/app`, mixing project code with environment-managed files and making source-control boundaries unclear.

### Consequences

The source can be versioned and imported independently of the environment. The legacy source copy is preserved until separately approved for removal.

## ADR-002: Retain Python 3.11.9 and existing dependencies during Stage 1

- Status: Accepted
- Date: 2026-12-22

No Python upgrade or dependency replacement is performed during foundation work. `backend/requirements.txt` remains the declared dependency file; dependency changes require a separate reason and verification.

## ADR-003: Initialize Git without an automatic first commit

- Status: Accepted
- Date: 2026-12-22

Git is initialized to establish repository safety and make changes inspectable. Files remain unstaged and uncommitted until the user explicitly approves a commit.

## ADR-004: Use built-in `unittest` and `httpx.MockTransport` for Stage 2 testing

- Status: Accepted
- Date: 2026-12-22

### Decision

Automated tests use Python's standard-library `unittest` (and `httpx.MockTransport` for HTTP tests) with no additional test dependencies.

### Context

`backend/requirements.txt` does not include `pytest`, and ADR-002 avoids unnecessary dependency changes.

### Consequences

Tests run immediately in the existing Python 3.11.9 virtual environment without modifying `backend/requirements.txt`. Discovery is run via `python -m unittest discover -s tests -v` from `backend/`.

## ADR-005: Additive, backward-compatible API response and `pydantic-settings` config

- Status: Accepted
- Date: 2026-12-22

### Decision

`AnalyzeRepositoryResponse` preserves all existing response field names and semantics (including `total_files_in_tree` and `skipped_files`) while adding optional Stage 2 fields (`commit_sha`, `tree_sha`, `diagnostics`, `rate_limit`). Runtime limits and optional `GITHUB_TOKEN` are centralized in `app.core.config.Settings` using `pydantic-settings` (with `python-dotenv` verified installed and env vars working independently of `.env`).

### Context

Stage 2 introduces deterministic snapshot metadata, structured collection diagnostics, and rate-limit observability while maintaining compatibility with existing callers.

### Consequences

Existing consumers continue to see unchanged field names and meanings. New fields can be populated incrementally across Substages 2.2–2.5 without breaking earlier substages.

## ADR-006: Pin raw fetches to `commit_sha` with local Git blob SHA-1 verification

- Status: Accepted
- Date: 2026-12-22

### Decision

Resolve `default_branch` to an immutable `(commit_sha, tree_sha)` via `GET /repos/{owner}/{repo}/branches/{branch}`, fetch the recursive tree by `tree_sha`, download raw content from `raw.githubusercontent.com/{owner}/{repo}/{commit_sha}/{encoded_path}`, and verify every file locally with Git blob SHA-1 (`sha1(b"blob " + str(len(content)).encode("ascii") + b"\0" + content)`). Send `Authorization` only to `api.github.com`, never to `raw.githubusercontent.com`.

### Alternatives considered

- Fetching every file via `GET /repos/{owner}/{repo}/git/blobs/{blob_sha}` guarantees integrity via the REST API, but consumes 1 API request per file and exhausts the 60 req/hr unauthenticated quota on just 1–2 repositories.
- Fetching raw content by mutable branch name saves 1 API call but risks content drift if the branch advances mid-ingestion.

### Consequences

Each ingestion uses 3 REST API calls (metadata, branch, tree) plus quota-free raw fetches with cryptographic blob verification and zero credential leakage to raw hosts.

## ADR-007: Separate language-agnostic `FileFilter` from `detect_file_type()`

- Status: Accepted
- Date: 2026-12-22

### Decision

Extract safety, noise, binary-extension, lockfile, database, and generated-artifact exclusions into `backend/app/services/file_filter.py` returning `FilterDecision(exclude, reason)`. Keep `detect_file_type()` inside `GitHubService` as best-effort classification independent of collection eligibility.

### Alternatives considered

- Maintaining a programming-language allowlist was rejected because it violates RepoMind AI's language-agnostic ingestion principle.
- Relying only on post-fetch NUL/UTF-8 checks for known binary extensions was rejected because it wastes HTTP requests and `MAX_FILES` slots on images/archives.

### Consequences

Unknown extensions remain eligible for collection and classification as `"unknown"`/`"text"`, while structured filter reasons feed directly into `CollectionDiagnostics`.

## ADR-008: Use `tree-sitter-language-pack==2.2.0` `process()` behind an extensible `ParserRegistry`

- Status: Accepted
- Date: 2026-12-22

### Decision

Wrap `tree-sitter-language-pack==2.2.0` (`detect_language_from_path`, `get_language`, `process`) behind a `ParserBackend` protocol and lazy-caching `ParserRegistry`. Normalize all spans to 1-based inclusive `SourceLocation`, promote `function` children of container types (`class`, `interface`, `struct`, `trait`, `impl`) to `method`, and use `metrics.error_count > 0` (in addition to `result.diagnostics`) to classify malformed files as `partial`. Expose Stage 3 via the additive `POST /api/repository/structure` endpoint while keeping `POST /api/repository/analyze` unchanged.

### Alternatives considered

- Adding standalone `tree-sitter-python` / `tree-sitter-javascript` / `tree-sitter-typescript` / `tree-sitter-go` wheels would avoid on-demand grammar downloads but adds extra dependencies to `backend/requirements.txt` (deferred per ADR-002).
- Using `get_parser()` from older `tree-sitter-language-pack` versions is not available in v2.2.0.
- Embedding full symbol graphs directly into `POST /api/repository/analyze` would bloat Stage 2 responses and break separation of concerns.

### Consequences

Zero new dependencies are introduced, Stage 2 stays fast and backward-compatible, unknown/unsupported files remain eligible and return structured `unsupported_language` or `parser_unavailable` statuses, and additional languages can be supported without rewriting orchestration services.

## ADR-009: SQLite with float32 BLOB vectors for Stage 4 persistent chunk storage

- Status: Accepted
- Date: 2026-12-22

### Decision

Use Python's built-in `sqlite3` (`backend/app/repositories/chunk_store.py`) to persist `code_chunks` and `indexed_repositories`, storing embeddings as little-endian float32 BLOBs via stdlib `struct` and computing exact cosine similarity in pure Python. Enforce idempotency by deleting and inserting within a transaction per `(repository, commit_sha)` with deterministic SHA-256 `chunk_id` primary keys.

### Alternatives considered

- Adding PostgreSQL + `pgvector` or ChromaDB would introduce external infrastructure/dependencies before MVP validation (violating ADR-002).
- Storing embeddings in memory only would lose indexed repositories on restart.

### Consequences

Zero new dependencies and zero external DB setup are required. `ChunkStore` exposes a clean boundary so PostgreSQL + `pgvector` or ChromaDB can replace it later for large-scale deployments without changing retrieval or API layers.

## ADR-010: Provider-independent Embedding & LLM interfaces with direct Gemini REST via `httpx`

- Status: Accepted
- Date: 2026-12-22

### Decision

Define `EmbeddingProvider` and `LLMProvider` protocols and implement `GeminiEmbeddingProvider` (`text-embedding-004`, batched `batchEmbedContents`) and `GeminiLLMProvider` (`gemini-2.0-flash`, `generateContent`) directly over `httpx` using `GEMINI_API_KEY` from `Settings`. Raise explicit `...UnavailableError` when unconfigured instead of substituting fake local embeddings. Wrap retrieved evidence inside `<evidence>` tags with strict prompt-injection and citation rules, and short-circuit with `insufficient_evidence=True` when retrieval returns no chunks.

### Alternatives considered

- Installing `google-genai` or LangChain adds heavy dependencies not needed for two REST endpoints.
- Falling back to hash-based fake embeddings silently in production would misrepresent retrieval quality.

### Consequences

Free-tier Gemini models work out of the box once `GEMINI_API_KEY` is provided, tests remain 100% deterministic and offline via mocked providers/`httpx.MockTransport`, and providers can be swapped without modifying chunking, retrieval, or routes.

## ADR-011: Persist Stage 3 dependency edges and symbol references in SQLite per `(repository, commit_sha)`

- Status: Accepted
- Date: 2026-12-23

### Decision

Extend `ChunkStore` with additive `file_dependencies` and `symbol_references` tables scoped strictly by `(repository, commit_sha)`, written atomically during `upsert_repository_chunks()`. Keep Stage 5 retrieval expansion (`expand_dependencies`, `symbol_aware`, `expand_context`) opt-in by default (`False`) and strictly bounded by `max_dependency_hops`, `max_expanded_chunks`, and `max_context_chars`.

### Alternatives considered

- Adding a dedicated graph database (e.g., Neo4j) would introduce heavy external infrastructure before MVP scale requires it.
- Re-parsing GitHub repositories on every query would be slow and consume GitHub API quota.

### Consequences

Zero new dependencies are introduced, cross-file retrieval and commit impact analysis run locally with exact commit isolation, legacy snapshots without graph rows continue working unchanged, and existing API contracts remain 100% backward-compatible.

## ADR-012: Snapshot-based commit comparison and dependency impact analysis

- Status: Accepted
- Date: 2026-12-23

### Decision

Implement `CommitDiffService` over two indexed snapshots in `ChunkStore` (`added_files`, `removed_files`, `modified_files` with symbol changes, `unchanged_files`, and incoming-edge `impacted_files`) exposed via `POST /api/repository/compare`, alongside `GET /api/repository/snapshots` and `GET /api/repository/dependencies`.

### Alternatives considered

- Calling GitHub's Compare Commits API on demand would consume API rate limits and would not reflect the repository's indexed symbol/dependency graph.

### Consequences

Commit comparisons are deterministic, fast, work offline against indexed snapshots, preserve both commits independently, and compute transitive impact using the repository's persisted dependency graph.
