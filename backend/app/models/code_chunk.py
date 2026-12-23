from pydantic import BaseModel, Field


class CodeChunk(BaseModel):
    """Searchable code/text chunk with full provenance metadata."""

    chunk_id: str
    repository: str
    commit_sha: str | None = None
    file_path: str
    file_sha: str
    language: str
    file_type: str
    chunk_type: str = "generic"  # "symbol", "heading", "generic"
    symbol_id: str | None = None
    symbol_name: str | None = None
    symbol_kind: str | None = None
    parent_id: str | None = None
    parent_name: str | None = None
    start_line: int
    end_line: int
    content: str


class IndexedChunkRecord(BaseModel):
    """Chunk paired with its embedding metadata stored in the index."""

    chunk: CodeChunk
    embedding_model: str
    embedding_dim: int


class SearchFilters(BaseModel):
    """Optional metadata filters for semantic and structural retrieval."""

    repository: str | None = None
    file_path: str | None = None
    language: str | None = None
    commit_sha: str | None = None
    symbol_name: str | None = None


class SearchResult(BaseModel):
    """Ranked semantic/structural search hit with provenance metadata."""

    chunk_id: str
    score: float
    repository: str
    commit_sha: str | None = None
    file_path: str
    language: str
    file_type: str
    chunk_type: str
    symbol_name: str | None = None
    symbol_kind: str | None = None
    parent_name: str | None = None
    start_line: int
    end_line: int
    content: str

    # Additive Stage 5 provenance fields
    retrieval_source: str = "semantic"  # "semantic" | "symbol" | "dependency" | "context"
    relation_type: str | None = None  # e.g. "imports" | "imported_by" | "parent_symbol" | "adjacent" | "symbol_match"
    related_to_path: str | None = None
    hop_distance: int = 0


class SearchResponse(BaseModel):
    """Response envelope for semantic and structural repository search."""

    query: str
    total_chunks_searched: int
    results: list[SearchResult] = Field(default_factory=list)
    message: str | None = None

    # Additive Stage 5 diagnostics
    expanded_chunks: int = 0
    matched_symbols: list[str] = Field(default_factory=list)


class Citation(BaseModel):
    """Source citation backing a grounded RAG answer."""

    file_path: str
    start_line: int
    end_line: int
    symbol_name: str | None = None
    language: str
    score: float

    # Additive Stage 5 provenance fields
    retrieval_source: str | None = None
    relation_type: str | None = None
    related_to_path: str | None = None
    hop_distance: int | None = None


class AnswerResponse(BaseModel):
    """Grounded answer response with explicit uncertainty handling."""

    question: str
    answer: str
    grounded: bool
    insufficient_evidence: bool
    citations: list[Citation] = Field(default_factory=list)
    chunks_used: int = 0
    model: str | None = None


class IndexRepositoryResponse(BaseModel):
    """Response returned after indexing a repository snapshot."""

    message: str
    repository: str
    commit_sha: str
    tree_sha: str
    total_files_analyzed: int
    chunks_created: int
    chunks_indexed: int
    embedding_model: str
    replaced_existing: bool

    # Additive Stage 5 persistence counts
    dependencies_indexed: int = 0
    references_indexed: int = 0


class SnapshotInfo(BaseModel):
    """Metadata for an indexed repository commit snapshot."""

    repository: str
    commit_sha: str
    tree_sha: str | None = None
    embedding_model: str
    chunk_count: int
    dependency_count: int = 0
    reference_count: int = 0
    indexed_at: str


class SnapshotsResponse(BaseModel):
    """List of indexed repository snapshots."""

    snapshots: list[SnapshotInfo] = Field(default_factory=list)


class DeleteSnapshotResponse(BaseModel):
    """Result of manually deleting an indexed repository snapshot."""

    message: str
    repository: str
    commit_sha: str
    chunks_deleted: int
    dependencies_deleted: int
    references_deleted: int


class PersistedDependencyEdge(BaseModel):
    """Dependency edge stored for a specific repository commit snapshot."""

    repository: str
    commit_sha: str
    source_path: str
    import_source: str
    module: str | None = None
    resolved_path: str | None = None
    classification: str
    items: list[str] = Field(default_factory=list)
    start_line: int
    end_line: int


class RepositoryDependenciesResponse(BaseModel):
    """Persisted dependency graph edges for a repository commit snapshot."""

    repository: str
    commit_sha: str
    total_dependencies: int
    internal_dependencies: int
    external_dependencies: int
    unresolved_dependencies: int
    dependencies: list[PersistedDependencyEdge] = Field(default_factory=list)


class SymbolChangeSummary(BaseModel):
    """Symbol-level change detected inside a modified file."""

    symbol_name: str
    symbol_kind: str | None = None
    change_type: str  # "added" | "removed" | "modified"
    base_lines: tuple[int, int] | None = None
    target_lines: tuple[int, int] | None = None


class FileChangeSummary(BaseModel):
    """File-level diff between two indexed commit snapshots."""

    file_path: str
    change_type: str  # "added" | "removed" | "modified"
    language: str
    base_file_sha: str | None = None
    target_file_sha: str | None = None
    symbol_changes: list[SymbolChangeSummary] = Field(default_factory=list)


class ImpactedFile(BaseModel):
    """File potentially impacted by changes to another file via dependency edges."""

    file_path: str
    impacted_by: list[str] = Field(default_factory=list)
    hop_distance: int = 1
    relation_type: str = "imported_by"


class CommitComparisonResponse(BaseModel):
    """Structured comparison and dependency-based impact report between two commits."""

    repository: str
    base_commit_sha: str
    target_commit_sha: str
    added_files: list[FileChangeSummary] = Field(default_factory=list)
    removed_files: list[FileChangeSummary] = Field(default_factory=list)
    modified_files: list[FileChangeSummary] = Field(default_factory=list)
    unchanged_files: int = 0
    impacted_files: list[ImpactedFile] = Field(default_factory=list)
    summary: str
