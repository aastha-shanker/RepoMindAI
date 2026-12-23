from app.models.code_intelligence import FileAnalysis, RepositoryAnalysis
from app.models.repository_file import RepositoryFile
from app.services.code_parser import CodeParser
from app.services.dependency_analyzer import DependencyAnalyzer


class CodeIntelligenceService:
    """Orchestrates per-file structural parsing and cross-file dependency analysis."""

    def __init__(
        self,
        code_parser: CodeParser | None = None,
        dependency_analyzer: DependencyAnalyzer | None = None,
    ):
        self.code_parser = code_parser or CodeParser()
        self.dependency_analyzer = dependency_analyzer or DependencyAnalyzer()

    def analyze_repository(
        self,
        *,
        repository: str,
        files: list[RepositoryFile],
        commit_sha: str | None = None,
        tree_sha: str | None = None,
    ) -> RepositoryAnalysis:
        file_analyses: list[FileAnalysis] = []
        language_breakdown: dict[str, int] = {}

        parsed_files = 0
        partial_files = 0
        unsupported_files = 0
        failed_files = 0
        total_symbols = 0
        total_imports = 0
        total_exports = 0

        for repo_file in files:
            analysis = self.code_parser.parse_file(repo_file)
            file_analyses.append(analysis)

            lang_key = analysis.language or "unknown"
            language_breakdown[lang_key] = language_breakdown.get(lang_key, 0) + 1

            if analysis.parse_status == "parsed":
                parsed_files += 1
            elif analysis.parse_status == "partial":
                partial_files += 1
            elif analysis.parse_status in {"unsupported_language", "parser_unavailable"}:
                unsupported_files += 1
            else:
                failed_files += 1

            total_symbols += len(analysis.symbols)
            total_imports += len(analysis.imports)
            total_exports += len(analysis.exports)

        dependencies = self.dependency_analyzer.analyze(file_analyses)
        internal_dependencies = sum(1 for d in dependencies if d.classification == "internal")
        external_dependencies = sum(1 for d in dependencies if d.classification == "external")
        unresolved_dependencies = sum(1 for d in dependencies if d.classification == "unresolved")

        return RepositoryAnalysis(
            repository=repository,
            commit_sha=commit_sha,
            tree_sha=tree_sha,
            total_files_analyzed=len(file_analyses),
            parsed_files=parsed_files,
            partial_files=partial_files,
            unsupported_files=unsupported_files,
            failed_files=failed_files,
            total_symbols=total_symbols,
            total_imports=total_imports,
            total_exports=total_exports,
            total_dependencies=len(dependencies),
            internal_dependencies=internal_dependencies,
            external_dependencies=external_dependencies,
            unresolved_dependencies=unresolved_dependencies,
            language_breakdown=language_breakdown,
            files=file_analyses,
            dependencies=dependencies,
        )
