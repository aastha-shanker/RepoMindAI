from pydantic import BaseModel, Field

from app.models.repository_file import RepositoryFile


class RateLimitInfo(BaseModel):
    """Observed GitHub API rate-limit metadata."""

    limit: int | None = None
    remaining: int | None = None
    reset_at: int | None = None
    retry_after_seconds: int | None = None


class SkippedFileEntry(BaseModel):
    """Diagnostic record for a single skipped or rejected file."""

    path: str
    reason: str
    detail: str | None = None


class CollectionDiagnostics(BaseModel):
    """Additive diagnostics describing tree discovery and file collection."""

    total_tree_entries: int
    total_blobs_in_tree: int
    non_blob_entries: int
    excluded_by_filter: int = 0
    filter_reason_counts: dict[str, int] = Field(default_factory=dict)
    skipped_empty_or_oversized: int = 0
    deferred_by_file_limit: int = 0
    candidate_files: int = 0
    collected_files: int = 0
    failed_or_rejected_files: int = 0
    collection_reason_counts: dict[str, int] = Field(default_factory=dict)
    skipped_samples: list[SkippedFileEntry] = Field(default_factory=list)
    truncated: bool = False


class AnalyzeRepositoryResponse(BaseModel):
    """Response model preserving existing fields and semantics with additive Stage 2 metadata."""

    # Existing fields (preserved names and semantics)
    message: str
    repository: str
    description: str | None = None
    language: str | None = None
    stars: int
    default_branch: str
    total_files_in_tree: int
    collected_files: int
    total_source_size_bytes: int
    skipped_files: int
    source_files: list[RepositoryFile]

    # Additive Stage 2 fields
    commit_sha: str | None = None
    tree_sha: str | None = None
    diagnostics: CollectionDiagnostics | None = None
    rate_limit: RateLimitInfo | None = None
