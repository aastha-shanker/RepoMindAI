from typing import Literal

from pydantic import BaseModel, Field


ParseStatus = Literal[
    "parsed",
    "partial",
    "unsupported_language",
    "parser_unavailable",
    "skipped_too_large",
    "failed",
]

DependencyClassification = Literal["internal", "external", "unresolved"]


class SourceLocation(BaseModel):
    """1-based inclusive source location."""

    start_line: int
    end_line: int
    start_column: int | None = None
    end_column: int | None = None


class CodeSymbol(BaseModel):
    """Normalized structural symbol extracted from source code."""

    id: str
    name: str
    kind: str
    file_path: str
    language: str
    parent_id: str | None = None
    parent_name: str | None = None
    signature: str | None = None
    location: SourceLocation
    snippet: str | None = None
    docstring: str | None = None


class SymbolReference(BaseModel):
    """Best-effort reference to a symbol (call or import) within a file."""

    name: str
    file_path: str
    location: SourceLocation
    context_symbol_id: str | None = None
    kind: str = "reference"


class ImportStatement(BaseModel):
    """Normalized import statement extracted from a source file."""

    file_path: str
    source: str
    module: str | None = None
    items: list[str] = Field(default_factory=list)
    alias: str | None = None
    is_wildcard: bool = False
    is_relative: bool = False
    location: SourceLocation


class ExportStatement(BaseModel):
    """Normalized export statement extracted from a source file."""

    file_path: str
    name: str
    kind: str
    location: SourceLocation


class FileDependency(BaseModel):
    """Resolved or classified dependency edge originating from a source file."""

    source_path: str
    import_source: str
    module: str | None = None
    resolved_path: str | None = None
    classification: DependencyClassification
    items: list[str] = Field(default_factory=list)
    location: SourceLocation


class ParseDiagnostic(BaseModel):
    """Diagnostic message emitted during parsing."""

    severity: str
    message: str
    location: SourceLocation | None = None


class FileAnalysis(BaseModel):
    """Structural analysis result for a single repository file."""

    file_path: str
    file_sha: str
    language: str
    file_type: str
    parse_status: ParseStatus
    symbols: list[CodeSymbol] = Field(default_factory=list)
    imports: list[ImportStatement] = Field(default_factory=list)
    exports: list[ExportStatement] = Field(default_factory=list)
    references: list[SymbolReference] = Field(default_factory=list)
    diagnostics: list[ParseDiagnostic] = Field(default_factory=list)


class RepositoryAnalysis(BaseModel):
    """Aggregated Stage 3 code intelligence result for a repository snapshot."""

    repository: str
    commit_sha: str | None = None
    tree_sha: str | None = None
    total_files_analyzed: int
    parsed_files: int
    partial_files: int
    unsupported_files: int
    failed_files: int
    total_symbols: int
    total_imports: int
    total_exports: int
    total_dependencies: int
    internal_dependencies: int
    external_dependencies: int
    unresolved_dependencies: int = 0
    language_breakdown: dict[str, int] = Field(default_factory=dict)
    files: list[FileAnalysis] = Field(default_factory=list)
    dependencies: list[FileDependency] = Field(default_factory=list)
