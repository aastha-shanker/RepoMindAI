import math

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field, HttpUrl

from app.api.routes import repository as repository_route
from app.core.config import get_settings
from app.models.code_chunk import (
    AnswerResponse,
    CommitComparisonResponse,
    DeleteSnapshotResponse,
    IndexRepositoryResponse,
    RepositoryDependenciesResponse,
    SearchFilters,
    SearchResponse,
    SnapshotsResponse,
)
from app.repositories.chunk_store import ChunkStore
from app.services.answer_service import (
    AnswerService,
    LLMProviderError,
    LLMProviderUnavailableError,
)
from app.services.chunking_service import ChunkingService
from app.services.commit_diff_service import CommitDiffService, SnapshotNotFoundError
from app.services.embedding_service import (
    EmbeddingAuthenticationError,
    EmbeddingBadRequestError,
    EmbeddingProviderError,
    EmbeddingProviderUnavailableError,
    EmbeddingRateLimitError,
    create_embedding_provider,
)
from app.services.github_service import (
    GitHubConnectionError,
    GitHubForbiddenError,
    GitHubNotFoundError,
    GitHubRateLimitError,
    GitHubTimeoutError,
    GitHubUpstreamError,
)
from app.services.retrieval_service import RetrievalService

router = APIRouter(tags=["Knowledge & Query"])

_settings = get_settings()
chunk_store: ChunkStore | None = None
chunking_service = ChunkingService(settings=_settings)
retrieval_service: RetrievalService | None = None
answer_service: AnswerService | None = None


def _get_chunk_store():
    global chunk_store
    if chunk_store is None:
        s = get_settings()
        if s.database_url:
            from app.repositories.postgres_chunk_store import PostgresChunkStore

            chunk_store = PostgresChunkStore(
                database_url=s.database_url,
                direct_url=s.direct_url,
                min_size=s.db_pool_min_size,
                max_size=s.db_pool_max_size,
            )
        else:
            chunk_store = ChunkStore(
                db_path=s.knowledge_db_path,
                busy_timeout_ms=s.sqlite_busy_timeout_ms,
            )
    return chunk_store


def _get_retrieval_service() -> RetrievalService:
    global retrieval_service
    if retrieval_service is None:
        retrieval_service = RetrievalService(
            chunk_store=_get_chunk_store(),
            settings=get_settings(),
        )
    return retrieval_service


def _get_answer_service() -> AnswerService:
    global answer_service
    if answer_service is None:
        answer_service = AnswerService(
            retrieval_service=_get_retrieval_service(),
            settings=get_settings(),
        )
    return answer_service


class IndexRepositoryRequest(BaseModel):
    url: HttpUrl
    commit_sha: str | None = Field(default=None, min_length=7, max_length=40)


class SearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=2000)
    repository: str | None = None
    file_path: str | None = None
    language: str | None = None
    commit_sha: str | None = None
    symbol_name: str | None = None
    top_k: int | None = Field(default=None, ge=1, le=20)
    min_score: float | None = Field(default=None, ge=-1.0, le=1.0)
    # Additive Stage 5 options
    expand_dependencies: bool | None = None
    symbol_aware: bool | None = None
    expand_context: bool | None = None
    max_dependency_hops: int | None = Field(default=None, ge=0, le=2)
    max_expanded_chunks: int | None = Field(default=None, ge=0, le=10)
    max_context_chars: int | None = Field(default=None, ge=500, le=50000)


class AskRequest(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    repository: str | None = None
    file_path: str | None = None
    language: str | None = None
    commit_sha: str | None = None
    symbol_name: str | None = None
    top_k: int | None = Field(default=None, ge=1, le=20)
    min_score: float | None = Field(default=None, ge=-1.0, le=1.0)
    # Additive Stage 5 options
    expand_dependencies: bool | None = None
    symbol_aware: bool | None = None
    expand_context: bool | None = None
    max_dependency_hops: int | None = Field(default=None, ge=0, le=2)
    max_expanded_chunks: int | None = Field(default=None, ge=0, le=10)
    max_context_chars: int | None = Field(default=None, ge=500, le=50000)


class CompareCommitsRequest(BaseModel):
    repository: str = Field(min_length=3, max_length=200)
    base_commit_sha: str = Field(min_length=4, max_length=64)
    target_commit_sha: str = Field(min_length=4, max_length=64)
    max_impact_hops: int = Field(default=2, ge=0, le=2)


def _resolve_embedding_provider():
    retrieval = _get_retrieval_service()
    if retrieval._embedding_provider is not None:
        return retrieval._embedding_provider
    return create_embedding_provider(get_settings())


def _raise_embedding_http_error(error: EmbeddingProviderError) -> None:
    if isinstance(error, EmbeddingProviderUnavailableError):
        raise HTTPException(status_code=503, detail=str(error))
    if isinstance(error, EmbeddingRateLimitError):
        headers = {}
        if error.retry_after_seconds is not None:
            headers["Retry-After"] = str(max(1, math.ceil(error.retry_after_seconds)))
        raise HTTPException(
            status_code=429,
            detail=str(error),
            headers=headers or None,
        )
    if isinstance(error, EmbeddingBadRequestError):
        raise HTTPException(status_code=400, detail=str(error))
    if isinstance(error, EmbeddingAuthenticationError):
        raise HTTPException(status_code=502, detail=str(error))
    raise HTTPException(status_code=502, detail=str(error))


@router.post("/api/repository/index", response_model=IndexRepositoryResponse)
async def index_repository(request: IndexRepositoryRequest):
    """Ingest (Stage 2), analyze (Stage 3), chunk, embed, and persist a repository snapshot + dependency graph."""
    try:
        owner, repo = repository_route.parse_github_url(str(request.url))

        result = await repository_route.github_service.ingest_repository(
            owner,
            repo,
            commit_sha=request.commit_sha,
        )
        metadata = result["metadata"]
        commit_sha = result["commit_sha"]
        tree_sha = result["tree_sha"]
        tree_entries = result["tree_entries"]

        if result["truncated"]:
            raise HTTPException(
                status_code=422,
                detail={
                    "message": (
                        "Repository tree is too large to retrieve "
                        "completely. Full ingestion is not supported yet."
                    ),
                    "repository": metadata["full_name"],
                    "default_branch": metadata["default_branch"],
                    "commit_sha": commit_sha,
                    "tree_sha": tree_sha,
                    "truncated": True,
                    "total_files_in_tree": len(tree_entries),
                },
            )

        # Lightweight expiry check + storage protection before calling embeddings
        store = _get_chunk_store()
        active_settings = get_settings()
        store.cleanup_expired_snapshots(active_settings.snapshot_retention_days)
        max_snapshots = active_settings.max_indexed_snapshots
        if max_snapshots > 0:
            is_existing = store.snapshot_exists(metadata["full_name"], commit_sha)
            if not is_existing and store.count_snapshots() >= max_snapshots:
                raise HTTPException(
                    status_code=507,
                    detail=(
                        f"Snapshot storage limit reached ({max_snapshots} indexed snapshots). "
                        "Re-indexing existing snapshots is still allowed, or increase "
                        "MAX_INDEXED_SNAPSHOTS to index additional repositories."
                    ),
                )

        collection = result["collection"]
        analysis = repository_route.code_intelligence_service.analyze_repository(
            repository=metadata["full_name"],
            files=collection["files"],
            commit_sha=commit_sha,
            tree_sha=tree_sha,
        )

        chunks = chunking_service.chunk_repository(
            analysis=analysis,
            files=collection["files"],
        )

        provider = _resolve_embedding_provider()
        embeddings = await provider.embed_texts([c.content for c in chunks]) if chunks else []

        references = [ref for fa in analysis.files for ref in fa.references]
        chunks_indexed, replaced_existing = _get_chunk_store().upsert_repository_chunks(
            repository=metadata["full_name"],
            commit_sha=commit_sha,
            tree_sha=tree_sha,
            chunks=chunks,
            embeddings=embeddings,
            embedding_model=provider.model_name,
            dependencies=analysis.dependencies,
            references=references,
        )

        return IndexRepositoryResponse(
            message="Repository indexed successfully",
            repository=metadata["full_name"],
            commit_sha=commit_sha,
            tree_sha=tree_sha,
            total_files_analyzed=analysis.total_files_analyzed,
            chunks_created=len(chunks),
            chunks_indexed=chunks_indexed,
            embedding_model=provider.model_name,
            replaced_existing=replaced_existing,
            dependencies_indexed=len(analysis.dependencies),
            references_indexed=len(references),
        )

    except HTTPException:
        raise
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error))
    except EmbeddingProviderError as error:
        _raise_embedding_http_error(error)
    except GitHubNotFoundError as error:
        raise HTTPException(status_code=404, detail=error.message)
    except GitHubRateLimitError as error:
        headers = {}
        if error.rate_limit and error.rate_limit.retry_after_seconds is not None:
            headers["Retry-After"] = str(error.rate_limit.retry_after_seconds)
        raise HTTPException(status_code=429, detail=error.message, headers=headers or None)
    except GitHubForbiddenError as error:
        raise HTTPException(status_code=403, detail=error.message)
    except GitHubTimeoutError as error:
        raise HTTPException(status_code=504, detail=error.message)
    except (GitHubConnectionError, GitHubUpstreamError) as error:
        raise HTTPException(status_code=502, detail=error.message)


@router.get("/api/repository/snapshots", response_model=SnapshotsResponse)
async def list_repository_snapshots(repository: str | None = Query(default=None)):
    """List indexed repository commit snapshots with chunk/dependency/reference counts."""
    snapshots = _get_chunk_store().list_snapshots(repository=repository)
    return SnapshotsResponse(snapshots=snapshots)


@router.delete("/api/repository/snapshot", response_model=DeleteSnapshotResponse)
async def delete_repository_snapshot(
    repository: str = Query(..., min_length=3),
    commit_sha: str = Query(..., min_length=4),
):
    """Manually delete an indexed snapshot and all associated chunks, dependencies, and references."""
    deleted = _get_chunk_store().delete_snapshot(repository, commit_sha)
    if deleted is None:
        raise HTTPException(
            status_code=404,
            detail=f"Snapshot '{repository}@{commit_sha}' is not indexed.",
        )
    return DeleteSnapshotResponse(
        message="Snapshot deleted successfully",
        repository=repository,
        commit_sha=commit_sha,
        **deleted,
    )


@router.get("/api/repository/dependencies", response_model=RepositoryDependenciesResponse)
async def get_repository_dependencies(
    repository: str = Query(..., min_length=3),
    commit_sha: str = Query(..., min_length=4),
):
    """Return persisted dependency graph edges for a specific indexed commit snapshot."""
    store = _get_chunk_store()
    if not store.snapshot_exists(repository, commit_sha):
        raise HTTPException(
            status_code=404,
            detail=f"Snapshot '{repository}@{commit_sha}' is not indexed.",
        )
    edges = store.get_dependencies(repository, commit_sha)
    internal_cnt = sum(1 for e in edges if e.classification == "internal")
    external_cnt = sum(1 for e in edges if e.classification == "external")
    unresolved_cnt = sum(1 for e in edges if e.classification == "unresolved")
    return RepositoryDependenciesResponse(
        repository=repository,
        commit_sha=commit_sha,
        total_dependencies=len(edges),
        internal_dependencies=internal_cnt,
        external_dependencies=external_cnt,
        unresolved_dependencies=unresolved_cnt,
        dependencies=edges,
    )


@router.post("/api/repository/compare", response_model=CommitComparisonResponse)
async def compare_repository_commits(request: CompareCommitsRequest):
    """Compare two indexed commit snapshots and report file, symbol, and dependency impact changes."""
    try:
        diff_service = CommitDiffService(_get_chunk_store())
        return diff_service.compare_snapshots(
            repository=request.repository,
            base_commit_sha=request.base_commit_sha,
            target_commit_sha=request.target_commit_sha,
            max_impact_hops=request.max_impact_hops,
        )
    except SnapshotNotFoundError as error:
        raise HTTPException(status_code=404, detail=str(error))


@router.post("/api/query/search", response_model=SearchResponse)
async def semantic_search(request: SearchRequest):
    """Search indexed repository chunks semantically with optional metadata filters and Stage 5 expansion."""
    try:
        filters = SearchFilters(
            repository=request.repository,
            file_path=request.file_path,
            language=request.language,
            commit_sha=request.commit_sha,
            symbol_name=request.symbol_name,
        )
        return await _get_retrieval_service().search(
            query=request.query,
            filters=filters,
            top_k=request.top_k,
            min_score=request.min_score,
            expand_dependencies=request.expand_dependencies,
            symbol_aware=request.symbol_aware,
            expand_context=request.expand_context,
            max_dependency_hops=request.max_dependency_hops,
            max_expanded_chunks=request.max_expanded_chunks,
            max_context_chars=request.max_context_chars,
        )
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error))
    except EmbeddingProviderError as error:
        _raise_embedding_http_error(error)


@router.post("/api/query/ask", response_model=AnswerResponse)
async def ask_repository(request: AskRequest):
    """Answer a question about indexed repositories grounded in retrieved citations."""
    try:
        filters = SearchFilters(
            repository=request.repository,
            file_path=request.file_path,
            language=request.language,
            commit_sha=request.commit_sha,
            symbol_name=request.symbol_name,
        )
        return await _get_answer_service().answer(
            question=request.question,
            filters=filters,
            top_k=request.top_k,
            min_score=request.min_score,
            expand_dependencies=request.expand_dependencies,
            symbol_aware=request.symbol_aware,
            expand_context=request.expand_context,
            max_dependency_hops=request.max_dependency_hops,
            max_expanded_chunks=request.max_expanded_chunks,
            max_context_chars=request.max_context_chars,
        )
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error))
    except LLMProviderUnavailableError as error:
        raise HTTPException(status_code=503, detail=str(error))
    except EmbeddingProviderError as error:
        _raise_embedding_http_error(error)
    except LLMProviderError as error:
        raise HTTPException(status_code=502, detail=str(error))
