# RepoMind AI — Project Context & Development Blueprint

> **Purpose of this document:** This is the source of truth for the RepoMind AI project. If the original ChatGPT conversation is lost, upload this file into a new conversation to restore the product vision, architecture, technical decisions, implementation status, and next steps.

- **Project name:** RepoMind AI
- **Product category:** AI-powered codebase intelligence and engineering assistant
- **Current version:** 0.1.0 (early prototype)
- **Document status:** Living project specification
- **Primary motivation:** Build a technically credible, independently developed project that demonstrates interest in AI-assisted software engineering and can be shared with Kota Taguchi in connection with the user's Jitera application.
- **Important positioning:** RepoMind AI is an independent prototype inspired by challenges in context-aware AI software development. It is not a Jitera product, official integration, or reproduction of Jitera's proprietary technology.

---

## 1. Executive summary

RepoMind AI is an AI-powered developer platform designed to help developers and engineering teams understand, explore, and reason about software repositories.

A developer should be able to provide a GitHub repository URL. RepoMind AI will inspect the repository, collect relevant text-based files, identify languages and file types where possible, analyze code structure, build searchable knowledge, and answer questions grounded in the repository.

The product should go beyond a generic chatbot that receives a few pasted code snippets. Its differentiator is a structured representation of the repository: files, symbols, imports, dependencies, modules, documentation, and relationships between components. AI responses should retrieve relevant evidence from this representation and cite the source files and locations used.

The long-term goal is to help with tasks such as:

- Understanding an unfamiliar codebase.
- Finding where a feature is implemented.
- Tracing how modules and services interact.
- Explaining functions, classes, APIs, and data flows.
- Investigating bugs and locating relevant code.
- Assessing which components may be affected by a proposed change.
- Helping a new developer onboard to an existing project.

The initial release will be deliberately narrower: ingest a public GitHub repository, collect and normalize its files, index useful content, and answer questions with source references. More advanced architecture and impact analysis will be added only after the underlying representation is reliable.

## 2. The problem

Understanding a real software repository is difficult, especially when a developer is new to the project.

A repository may contain:

- Hundreds or thousands of files.
- Multiple programming languages and frameworks.
- Application modules, services, and APIs.
- Database schemas and models.
- Build and deployment configuration.
- Tests, scripts, and documentation.
- Generated files, dependencies, and irrelevant assets.

A developer must discover which files matter, understand how they connect, and locate the implementation relevant to a task.

A generic LLM does not automatically know the current contents of a private or public repository. Even when code is supplied, isolated snippets can omit important context. A basic vector-search chatbot can also retrieve semantically similar text without understanding symbol definitions, imports, call relationships, or module boundaries.

RepoMind AI addresses this by creating a repository-specific knowledge layer before asking the LLM to reason.

## 3. Product vision and principles

### Vision

Make unfamiliar software repositories easier to understand by turning their contents and relationships into searchable, evidence-backed engineering context.

### Product principles

1. **Repository-grounded answers:** Answers should be based on retrieved repository evidence, not unsupported guesses.
2. **Language-agnostic ingestion:** The ingestion layer must not require a manually maintained allowlist of programming-language extensions.
3. **Structured understanding:** Preserve file paths, symbols, imports, relationships, and source locations wherever possible.
4. **Modular architecture:** Discovery, filtering, detection, parsing, indexing, retrieval, and answer generation must be separate responsibilities.
5. **Traceability:** Show which files and code locations support an answer.
6. **Honest uncertainty:** Say when repository evidence is insufficient. Do not invent relationships or implementation details.
7. **Safe-by-default ingestion:** Exclude credentials and sensitive files, enforce resource limits, and avoid executing repository code.
8. **Incremental delivery:** Build and test a working vertical slice before adding complex features.
9. **Human oversight:** Suggestions and proposed changes should remain reviewable; do not silently modify repositories.
10. **Defensible claims:** Document actual capabilities and measured results. Do not claim complete repository understanding when only a subset was ingested.

## 4. Intended users and use cases

### Primary users

- Software developers joining an unfamiliar project.
- Developers maintaining medium- or large-sized codebases.
- Students and individual developers exploring open-source projects.
- Engineering teams that need faster codebase discovery and onboarding.

### Example use cases

**A. Codebase onboarding**

Question: “How is this application organized, and where does its backend start?”

Expected behavior: Summarize the repository structure and point to relevant entry points and files.

**B. Feature discovery**

Question: “Where is user authentication implemented?”

Expected behavior: Find likely routes, services, models, middleware, and tests, then explain their relationship with citations.

**C. Code explanation**

Question: “What does this function do, and what calls it?”

Expected behavior: Explain the function using its source and, where available, indexed references to callers.

**D. Change impact analysis**

Question: “If I change the sentiment-analysis pipeline, what other components might be affected?”

Expected behavior: Trace known imports, calls, API contracts, data models, and tests. Clearly distinguish confirmed relationships from possible downstream effects.

**E. Bug investigation**

Question: “Why might this endpoint return an empty result?”

Expected behavior: Retrieve the endpoint, relevant service logic, data access code, and tests; identify plausible causes supported by evidence. Do not claim a diagnosis without sufficient evidence.

## 5. Product scope and release strategy

### MVP — first usable product

The MVP should support:

1. Accepting a public GitHub repository URL.
2. Validating the URL and resolving repository metadata.
3. Discovering repository files through GitHub's Git Trees API.
4. Filtering unsafe, irrelevant, generated, binary, and oversized files.
5. Fetching and normalizing eligible text files.
6. Detecting language and file type where possible.
7. Parsing supported languages into useful structural information.
8. Splitting content into searchable chunks while preserving source metadata.
9. Generating embeddings and indexing chunks.
10. Accepting a natural-language question about the repository.
11. Retrieving relevant evidence and generating an answer with file references.

### Later capabilities

After the MVP is reliable:

- Repository architecture visualization.
- Symbol and dependency graph.
- Cross-file and cross-module tracing.
- Change impact analysis.
- Bug investigation workflow.
- Pull-request or diff analysis.
- Multiple repositories and persistent workspaces.
- Authenticated private repository support.
- Incremental re-indexing when commits change.
- Human-reviewed change proposals or patches.

These are roadmap items, not features to claim as already implemented.

### Explicit non-goals for the first MVP

- Replacing an IDE.
- Autonomously making and pushing code changes.
- Guaranteeing perfect understanding of every language or framework.
- Executing untrusted repository code.
- Supporting every GitHub repository size without limits.
- Reproducing any proprietary Jitera implementation.

## 6. End-to-end system approach

The intended data flow is:

```text
User submits GitHub repository URL
                 |
                 v
       URL validation and parsing
                 |
                 v
       GitHub repository metadata
                 |
                 v
       Git Trees API discovery
                 |
                 v
      File filtering and selection
                 |
                 v
       Safe content collection
                 |
                 v
      Normalized RepositoryFile data
                 |
                 v
       Language / file-type detection
                 |
                 v
        Language-aware parsing
                 |
                 v
       Symbols, imports, relationships
                 |
                 v
       Chunking and metadata enrichment
                 |
                 v
          Embedding generation
                 |
                 v
        Vector + structured storage
                 |
                 v
       User asks a repository question
                 |
                 v
        Retrieval and context assembly
                 |
                 v
       LLM generates evidence-backed answer
                 |
                 v
       Answer with file and line references
```

### Stage 1 — Repository discovery

Input: GitHub repository URL.

Responsibilities:

- Validate host and URL format.
- Extract owner and repository name.
- Fetch repository metadata.
- Resolve the default branch.
- Retrieve the recursive Git tree.
- Detect truncated tree responses and handle them explicitly.

Primary API endpoints:

- `GET https://api.github.com/repos/{owner}/{repo}`
- `GET https://api.github.com/repos/{owner}/{repo}/git/trees/{branch}?recursive=1`

### Stage 2 — File filtering

The ingestion layer should use general safety and usefulness rules, not a language allowlist.

Potential exclusions:

- Git internals and dependency directories.
- Build output and generated artifacts.
- Lock files when they add little retrieval value.
- Binary content and images.
- Files over configured size limits.
- Secrets, private keys, credentials, and environment files.
- Files that are likely generated or minified, subject to configurable rules.

Important: filtering is not the same as language detection. An unfamiliar language file can still be valid text and should not be discarded just because a detector does not recognize it.

### Stage 3 — Language-agnostic content collection

Responsibilities:

- Fetch eligible blobs.
- Decode text safely.
- Reject binary or invalid content.
- Preserve path, SHA, size, branch, and repository identity.
- Enforce per-file, total-size, file-count, and concurrency limits.
- Return normalized file objects.

The collector should not need to know whether a file is Python, Rust, JavaScript, or another language.

### Stage 4 — File type and language detection

Detection should be best-effort and separate from collection.

Possible signals:

- File extension and filename.
- GitHub Linguist metadata, where available.
- Pygments lexer detection.
- Content-based detection as a fallback.
- MIME type for broad text/binary classification.

An unknown language is a valid outcome. The file may still be retained as text and indexed using generic chunking.

### Stage 5 — Structural parsing

Use language-aware parsers when available. Tree-sitter is a candidate because it supports many programming languages through grammar packages.

Extract, where supported:

- Functions and methods.
- Classes and interfaces.
- Imports and exports.
- Modules and namespaces.
- Type and schema definitions.
- Source spans and line numbers.

Do not force all files through one parser. Unsupported languages should fall back to generic text indexing.

### Stage 6 — Chunking and indexing

A chunk should retain useful metadata:

- Repository identifier and commit or branch.
- File path and file SHA.
- Language and file type.
- Chunk text.
- Start and end line.
- Symbol name and symbol type, when available.
- Related imports or module metadata, when available.

Prefer symbol-aware chunks for source code. Use heading-aware chunks for documentation and sensible text chunks for other files. Avoid splitting functions or classes arbitrarily when the parser can identify their boundaries.

Generate embeddings and store searchable chunks. A vector database is useful for semantic retrieval, but it is not a replacement for structured symbol and dependency storage.

### Stage 7 — Retrieval-augmented generation (RAG)

For a user question:

1. Interpret the question and identify likely retrieval needs.
2. Search relevant indexed chunks.
3. Optionally combine semantic search with keyword and symbol search.
4. Assemble a bounded context with file paths and line references.
5. Ask the LLM to answer only from supplied evidence.
6. Return citations to repository files and relevant line ranges.
7. Indicate when the evidence is incomplete or uncertain.

### Stage 8 — Architecture and impact analysis

This is a later capability. It requires more than embeddings.

Build structured relationships such as:

- File imports file or module.
- File defines symbol.
- Symbol calls symbol, when statically detectable.
- Route invokes service.
- Service accesses model or repository.
- Test covers symbol or module, when identifiable.

Impact analysis should traverse known relationships and explain its confidence. Static analysis will not capture all runtime behavior, dynamic imports, reflection, dependency injection, or external service behavior. The product must communicate these limitations.

## 7. Proposed technical stack

| Layer | Proposed technology | Purpose |
|---|---|---|
| Frontend | React + TypeScript | Product interface |
| Styling | Tailwind CSS | UI styling |
| Backend | Python + FastAPI | API and orchestration |
| HTTP | httpx | GitHub API and content requests |
| Validation/config | Pydantic, pydantic-settings | Data models and settings |
| Language detection | Pygments, GitHub metadata | Best-effort detection |
| Structural parsing | Tree-sitter / language pack | Syntax-aware extraction |
| Embeddings | Provider-independent embedding interface | Semantic indexing |
| Vector storage | PostgreSQL + pgvector or ChromaDB | Vector retrieval |
| Structured storage | PostgreSQL | Repositories, files, symbols, relationships |
| LLM | Configurable provider interface | Evidence-grounded responses |
| Source integration | GitHub REST API | Repository access |
| Deployment | Choose free/low-cost options after MVP | Hosting |

### Cost and provider strategy

The prototype should avoid requiring a paid subscription or payment card where feasible. Use provider interfaces so an embedding or LLM provider can be changed without rewriting ingestion and retrieval. Do not commit API keys. Check current free-tier limits before selecting a deployment provider.

## 8. Proposed backend organization

The structure below is the target direction. It is not a claim that every file already exists.

```text
repomind-ai/
|
|-- backend/
|   |-- app/
|   |   |-- main.py
|   |   |
|   |   |-- api/
|   |   |   |-- routes/
|   |   |       |-- health.py
|   |   |       |-- repository.py
|   |   |       |-- query.py
|   |   |
|   |   |-- core/
|   |   |   |-- config.py
|   |   |   |-- security.py
|   |   |
|   |   |-- models/
|   |   |   |-- repository_file.py
|   |   |   |-- repository.py
|   |   |   |-- code_chunk.py
|   |   |
|   |   |-- services/
|   |   |   |-- github_service.py
|   |   |   |-- file_filter.py
|   |   |   |-- file_detector.py
|   |   |   |-- code_parser.py
|   |   |   |-- chunking_service.py
|   |   |   |-- embedding_service.py
|   |   |   |-- retrieval_service.py
|   |   |   |-- answer_service.py
|   |   |
|   |   |-- repositories/
|   |   |   |-- repository_store.py
|   |   |   |-- chunk_store.py
|   |   |
|   |   |-- tests/
|   |
|   |-- requirements.txt
|   |-- .env.example
|
|-- frontend/
|
|-- README.md
|-- PROJECT_CONTEXT.md
```

## 9. Current implementation status

This section records the state reached in the development conversation. It should be updated whenever code changes.

### Environment

- Editor: VS Code.
- Python: 3.12.
- Backend framework: FastAPI.
- HTTP client: httpx.
- Pydantic models are being introduced.
- Pygments has been selected for best-effort language detection.
- Tree-sitter packages were installed during the earlier implementation, but structural parsing has not yet been implemented.

### Implemented and tested

**Backend foundation**

- FastAPI application created.
- Root endpoint created.
- Health endpoint created.
- Swagger docs available at `/docs`.
- User confirmed the backend health check works.

**GitHub repository metadata**

- Public GitHub repository URL accepted by the API.
- Owner and repository extracted.
- Repository metadata retrieved.
- Default branch and repository details returned.
- Recursive Git tree retrieved.
- User confirmed the metadata endpoint works.

### Implemented in code but still needs verification

**Source-file collection**

- Git tree blobs selected.
- Source contents fetched from `raw.githubusercontent.com`.
- File-size and total-size limits introduced.
- Binary content rejected.
- UTF-8 decoding used.
- Concurrency limit introduced.
- File count capped for prototype safety.

**Language-agnostic refactor**

- `RepositoryFile` Pydantic model introduced.
- Manual supported-extension allowlist removed from the collector.
- General path exclusions introduced.
- Best-effort language detection using Pygments introduced.
- Documentation and configuration file classification introduced.
- Unknown languages intended to remain eligible for text indexing.

The refactored implementation has not yet been confirmed through successful tests across multiple repositories. Do not mark it complete until tested.

### Current prototype limits

The latest proposed collector uses:

- Maximum file size: 500 KB.
- Maximum total collected content: 5 MB.
- Maximum candidate files: 30.
- Maximum concurrent content requests: 8.

These are prototype safeguards, not permanent product requirements.

### Important implementation corrections and caveats

1. **Pygments API:** `get_lexer_for_filename(path, content)` is not the correct call. Use `get_lexer_for_filename(path)` for filename-based detection, and if that fails, `guess_lexer_for_filename(path, content)` for content-assisted detection. Handle `ClassNotFound` and other expected detection errors.
2. **Model serialization:** Pydantic objects in API responses should be converted with `file.model_dump()` or returned through a properly typed response model.
3. **HTTP error handling:** `repository.py` must import `httpx` if it catches `httpx.HTTPError`. GitHub 404, 403, 429, 5xx, and network errors should eventually be mapped to clear API errors.
4. **GitHub API limits:** Add rate-limit awareness and consider conditional requests or authentication for higher limits. Do not retry indefinitely.
5. **Raw file retrieval:** Raw URLs should be constructed from validated owner, repository, branch, and encoded file path. For stronger integrity and consistency, consider retrieving Git blobs by SHA through the GitHub API rather than assuming the branch remains unchanged between tree discovery and file retrieval.
6. **Snapshot consistency:** Resolve and retain the commit SHA. Ingestion should refer to a fixed commit rather than a branch that may move during collection.
7. **File filtering:** The current directory and filename exclusions are a starting point, not a complete secret-detection system. Add secret scanning and generated/minified-file detection carefully.
8. **Unknown file types:** Do not assume every file with a text MIME type is source code. Preserve a broad `text` category and keep detection separate from eligibility.
9. **Tree truncation:** A truncated recursive Git tree must not be treated as a complete repository. Implement a fallback strategy, such as non-recursive traversal, before claiming full coverage.
10. **No execution of repository code:** Never run scripts, build steps, package hooks, or binaries from an untrusted repository as part of ingestion.

## 10. Immediate next steps

Before implementing additional product features, complete and test the current ingestion refactor.

### Milestone A — Verify language-agnostic ingestion

- [ ] Correct the Pygments detection calls.
- [ ] Confirm `RepositoryFile` serialization.
- [ ] Test a Python repository.
- [ ] Test a JavaScript/TypeScript repository.
- [ ] Test a Go repository.
- [ ] Verify documentation and configuration files are retained.
- [ ] Verify binary files and sensitive paths are excluded.
- [ ] Verify unknown text languages do not break ingestion.
- [ ] Inspect actual file paths, sizes, and detection results.
- [ ] Handle GitHub API errors and truncated trees.

### Milestone B — Structural code understanding

- [ ] Define a normalized `CodeChunk` or `CodeSymbol` model.
- [ ] Integrate Tree-sitter for selected languages.
- [ ] Extract functions, classes, imports, and line ranges.
- [ ] Keep generic text fallback for unsupported languages.
- [ ] Add tests using small fixture repositories.

### Milestone C — Searchable knowledge layer

- [ ] Choose storage after comparing project needs and cost.
- [ ] Implement chunking with source metadata.
- [ ] Add an embedding provider interface.
- [ ] Generate and store embeddings.
- [ ] Implement semantic and keyword retrieval.
- [ ] Test retrieval quality with known questions.

### Milestone D — Context-aware question answering

- [ ] Add a query endpoint.
- [ ] Retrieve relevant source chunks.
- [ ] Build a grounded prompt.
- [ ] Generate answers through a configurable LLM provider.
- [ ] Return file and line references.
- [ ] Test unsupported questions and insufficient-evidence behavior.

### Milestone E — User interface and demo

- [ ] Build repository submission UI.
- [ ] Show ingestion progress and repository summary.
- [ ] Show collected files and language breakdown.
- [ ] Build a chat/exploration interface.
- [ ] Display source citations.
- [ ] Deploy the working MVP.
- [ ] Write a clear README and record a 60–90 second demo.

## 11. Testing philosophy

Do not test only whether an endpoint returns HTTP 200. Test whether the product's claims are true.

Suggested test repositories:

- `fastapi/fastapi` — Python-heavy project.
- `facebook/react` — JavaScript and TypeScript project.
- `golang/go` — Go project.

For each repository, inspect:

- Metadata and resolved commit.
- Number of tree entries.
- Number of candidate files.
- Number of successfully collected files.
- Total bytes collected.
- File paths and detected languages.
- Exclusion behavior.
- Failed requests and reasons.
- Whether the tree was truncated.

Also create small local fixtures for binary files, secrets, oversized files, unknown extensions, Unicode text, and nested excluded directories. Public repositories are useful integration tests, but deterministic fixtures are necessary for reliable unit tests.

## 12. Product quality and security requirements

- Never expose GitHub tokens or LLM API keys to the frontend.
- Store secrets in environment variables, not source code.
- Add request validation and timeouts.
- Limit repository size, file count, total content, and concurrent requests.
- Do not execute repository content.
- Avoid logging full source files or secret values.
- Treat repository content as untrusted input. It may contain prompt-injection instructions; retrieved code and documentation must be treated as data, not system instructions.
- Keep repository citations attached to retrieved chunks.
- Make indexing status and partial coverage visible to users.
- Do not silently present incomplete ingestion as complete.
- Consider licensing and repository access restrictions before offering persistent storage or public sharing.

## 13. How to position the project for Jitera

RepoMind AI is being developed as an independent project to demonstrate practical thinking about AI-assisted software engineering.

The relevant story is not “I built a clone of Jitera.” The story is:

“I was interested in the challenge of helping AI systems work with real software context, so I built a focused prototype that ingests GitHub repositories, structures codebase information, and aims to provide evidence-backed engineering assistance.”

When sharing with Kota Taguchi:

- Be transparent that it is an independent prototype.
- Share only capabilities that actually work.
- Link the live demo and GitHub repository when available.
- Keep the message concise and respectful.
- Explain one interesting engineering decision, such as separating language-agnostic ingestion from language-aware parsing.
- Do not imply endorsement, affiliation, or access to Jitera's internal systems.

The project should be useful and technically sound even if it does not lead to an interview.

## 14. Working agreement for future development sessions

When continuing this project in a new conversation:

1. Read this document before suggesting code changes.
2. Ask for or inspect the current implementation when necessary; do not assume the code exactly matches this document.
3. Preserve working functionality.
4. Explain the reason for important architectural decisions.
5. Prefer small, testable changes over large unverified rewrites.
6. Do not add a hardcoded language allowlist to the ingestion layer.
7. Keep language detection and language-specific parsing separate.
8. Update this document when the architecture, scope, or implementation status changes.
9. Clearly distinguish implemented, tested, planned, and experimental features.
10. Do not move to the next milestone until the current one has a meaningful test.

### Context prompt for a new ChatGPT conversation

If this project is continued in a new chat, upload this file and use:

> We are continuing RepoMind AI. Read the attached PROJECT_CONTEXT.md carefully and use it as the source of truth for the product vision, architecture, technical decisions, and progress. I use VS Code and Python 3.12. First, summarize the current state and identify the next unfinished milestone. Do not assume planned features are implemented. Help me continue incrementally, explain architectural decisions, and provide code that fits the existing project structure. Preserve the language-agnostic ingestion design.

---

**End of project context document.**
