from typing import Any

from tree_sitter import Parser

from app.core.config import Settings, get_settings
from app.models.code_intelligence import (
    CodeSymbol,
    ExportStatement,
    FileAnalysis,
    ImportStatement,
    ParseDiagnostic,
    SourceLocation,
    SymbolReference,
)
from app.models.repository_file import RepositoryFile
from app.services.dependency_analyzer import extract_module_specifier
from app.services.parser_registry import (
    GrammarUnavailableError,
    ParserRegistry,
    UnsupportedLanguageError,
)


_PARENT_METHOD_KINDS = frozenset({"class", "interface", "struct", "trait", "impl"})

_KIND_NORMALIZATION = {
    "class": "class",
    "interface": "interface",
    "struct": "struct",
    "enum": "enum",
    "trait": "trait",
    "type": "type_alias",
    "type_alias": "type_alias",
    "function": "function",
    "method": "method",
    "module": "module",
    "namespace": "namespace",
    "variable": "variable",
    "constant": "constant",
    "impl": "class",
    "named": "named",
    "default": "default",
    "reexport": "reexport",
}

_CALL_NODE_TYPES = frozenset({"call", "call_expression", "new_expression"})


def _normalize_kind(raw_kind: Any, *, has_container_parent: bool = False) -> str:
    text = str(raw_kind).strip().lower()
    if "." in text:
        text = text.split(".")[-1]
    normalized = _KIND_NORMALIZATION.get(text, text or "unknown")
    if normalized == "function" and has_container_parent:
        return "method"
    return normalized


def _span_to_location(span: Any) -> SourceLocation:
    start_line = getattr(span, "start_line", 0) + 1
    end_line = getattr(span, "end_line", 0) + 1
    start_col = getattr(span, "start_column", None)
    end_col = getattr(span, "end_column", None)
    return SourceLocation(
        start_line=max(1, start_line),
        end_line=max(start_line, end_line),
        start_column=start_col,
        end_column=end_col,
    )


class CodeParser:
    """Tree-sitter structural parser converting RepositoryFile into FileAnalysis."""

    def __init__(
        self,
        registry: ParserRegistry | None = None,
        settings: Settings | None = None,
    ):
        self.registry = registry or ParserRegistry()
        self.settings = settings or get_settings()

    def parse_file(self, repo_file: RepositoryFile) -> FileAnalysis:
        resolution = self.registry.resolve(
            repo_file.path,
            fallback_language=repo_file.language,
        )
        effective_language = resolution.language or repo_file.language or "unknown"

        if not resolution.available:
            status = (
                "parser_unavailable"
                if resolution.status == "parser_unavailable"
                else "unsupported_language"
            )
            diagnostics = []
            if resolution.detail:
                diagnostics.append(ParseDiagnostic(severity="info", message=resolution.detail))
            return FileAnalysis(
                file_path=repo_file.path,
                file_sha=repo_file.sha,
                language=effective_language,
                file_type=repo_file.file_type,
                parse_status=status,
                diagnostics=diagnostics,
            )

        encoded_size = len(repo_file.content.encode("utf-8"))
        if encoded_size > self.settings.parser_max_source_bytes:
            return FileAnalysis(
                file_path=repo_file.path,
                file_sha=repo_file.sha,
                language=effective_language,
                file_type=repo_file.file_type,
                parse_status="skipped_too_large",
                diagnostics=[
                    ParseDiagnostic(
                        severity="warning",
                        message=(
                            f"File size {encoded_size} exceeds parser limit "
                            f"{self.settings.parser_max_source_bytes}."
                        ),
                    )
                ],
            )

        try:
            result = self.registry.backend.process(
                repo_file.content,
                effective_language,
                timeout_ms=self.settings.parser_timeout_ms,
                max_source_bytes=self.settings.parser_max_source_bytes,
            )
        except UnsupportedLanguageError as error:
            return FileAnalysis(
                file_path=repo_file.path,
                file_sha=repo_file.sha,
                language=effective_language,
                file_type=repo_file.file_type,
                parse_status="unsupported_language",
                diagnostics=[ParseDiagnostic(severity="info", message=str(error))],
            )
        except GrammarUnavailableError as error:
            return FileAnalysis(
                file_path=repo_file.path,
                file_sha=repo_file.sha,
                language=effective_language,
                file_type=repo_file.file_type,
                parse_status="parser_unavailable",
                diagnostics=[ParseDiagnostic(severity="warning", message=str(error))],
            )
        except Exception as error:
            return FileAnalysis(
                file_path=repo_file.path,
                file_sha=repo_file.sha,
                language=effective_language,
                file_type=repo_file.file_type,
                parse_status="failed",
                diagnostics=[
                    ParseDiagnostic(
                        severity="error",
                        message=f"Parser failure: {type(error).__name__}: {error}",
                    )
                ],
            )

        lines = repo_file.content.splitlines()
        symbols: list[CodeSymbol] = []
        for item in getattr(result, "structure", None) or []:
            self._collect_structure_item(
                item=item,
                file_path=repo_file.path,
                language=effective_language,
                lines=lines,
                symbols=symbols,
                parent_id=None,
                parent_name=None,
                parent_kind=None,
            )

        imports = self._extract_imports(result, repo_file.path, effective_language)
        exports = self._extract_exports(result, repo_file.path)
        diagnostics = self._extract_diagnostics(result)
        references = self._extract_references(
            repo_file=repo_file,
            language=effective_language,
            symbols=symbols,
            imports=imports,
        )

        error_count = 0
        metrics = getattr(result, "metrics", None)
        if metrics is not None:
            error_count = getattr(metrics, "error_count", 0) or 0

        has_diag_errors = any(d.severity.lower() == "error" for d in diagnostics)
        if error_count > 0 and not has_diag_errors:
            diagnostics.append(
                ParseDiagnostic(
                    severity="error",
                    message=f"Syntax errors detected (error_count={error_count}).",
                )
            )
            has_diag_errors = True

        parse_status = "partial" if has_diag_errors else "parsed"

        return FileAnalysis(
            file_path=repo_file.path,
            file_sha=repo_file.sha,
            language=effective_language,
            file_type=repo_file.file_type,
            parse_status=parse_status,
            symbols=symbols,
            imports=imports,
            exports=exports,
            references=references,
            diagnostics=diagnostics,
        )

    def _slice_snippet(self, lines: list[str], start_line: int, end_line: int) -> str | None:
        if not lines:
            return None
        start_idx = max(0, start_line - 1)
        end_idx = min(len(lines), end_line)
        if start_idx >= end_idx:
            return None
        text = "\n".join(lines[start_idx:end_idx])
        limit = self.settings.parser_max_snippet_chars
        if len(text) > limit:
            return text[:limit]
        return text

    def _collect_structure_item(
        self,
        *,
        item: Any,
        file_path: str,
        language: str,
        lines: list[str],
        symbols: list[CodeSymbol],
        parent_id: str | None,
        parent_name: str | None,
        parent_kind: str | None,
    ) -> None:
        name = getattr(item, "name", None) or "<anonymous>"
        has_container_parent = parent_kind in _PARENT_METHOD_KINDS
        kind = _normalize_kind(getattr(item, "kind", "unknown"), has_container_parent=has_container_parent)
        span = getattr(item, "span", None)
        location = _span_to_location(span) if span is not None else SourceLocation(start_line=1, end_line=1)

        scope = parent_name or "root"
        symbol_id = f"{file_path}:{scope}:{kind}:{name}:{location.start_line}"
        snippet = self._slice_snippet(lines, location.start_line, location.end_line)

        symbols.append(
            CodeSymbol(
                id=symbol_id,
                name=name,
                kind=kind,
                file_path=file_path,
                language=language,
                parent_id=parent_id,
                parent_name=parent_name,
                signature=getattr(item, "signature", None),
                location=location,
                snippet=snippet,
                docstring=getattr(item, "doc_comment", None),
            )
        )

        for child in getattr(item, "children", None) or []:
            self._collect_structure_item(
                item=child,
                file_path=file_path,
                language=language,
                lines=lines,
                symbols=symbols,
                parent_id=symbol_id,
                parent_name=name,
                parent_kind=kind,
            )

    @staticmethod
    def _extract_imports(result: Any, file_path: str, language: str) -> list[ImportStatement]:
        extracted: list[ImportStatement] = []
        for imp in getattr(result, "imports", None) or []:
            raw_source = getattr(imp, "source", "") or ""
            module, is_relative = extract_module_specifier(raw_source, language)
            span = getattr(imp, "span", None)
            location = _span_to_location(span) if span is not None else SourceLocation(start_line=1, end_line=1)
            extracted.append(
                ImportStatement(
                    file_path=file_path,
                    source=raw_source,
                    module=module,
                    items=list(getattr(imp, "items", None) or []),
                    alias=getattr(imp, "alias", None),
                    is_wildcard=bool(getattr(imp, "is_wildcard", False)),
                    is_relative=is_relative,
                    location=location,
                )
            )
        return extracted

    @staticmethod
    def _extract_exports(result: Any, file_path: str) -> list[ExportStatement]:
        extracted: list[ExportStatement] = []
        for exp in getattr(result, "exports", None) or []:
            span = getattr(exp, "span", None)
            location = _span_to_location(span) if span is not None else SourceLocation(start_line=1, end_line=1)
            extracted.append(
                ExportStatement(
                    file_path=file_path,
                    name=getattr(exp, "name", "") or "<anonymous>",
                    kind=_normalize_kind(getattr(exp, "kind", "named")),
                    location=location,
                )
            )
        return extracted

    @staticmethod
    def _extract_diagnostics(result: Any) -> list[ParseDiagnostic]:
        extracted: list[ParseDiagnostic] = []
        for diag in getattr(result, "diagnostics", None) or []:
            severity = str(getattr(diag, "severity", "warning")).strip().lower()
            if "." in severity:
                severity = severity.split(".")[-1]
            span = getattr(diag, "span", None)
            location = _span_to_location(span) if span is not None else None
            extracted.append(
                ParseDiagnostic(
                    severity=severity,
                    message=str(getattr(diag, "message", "")),
                    location=location,
                )
            )
        return extracted

    def _extract_references(
        self,
        *,
        repo_file: RepositoryFile,
        language: str,
        symbols: list[CodeSymbol],
        imports: list[ImportStatement],
    ) -> list[SymbolReference]:
        references: list[SymbolReference] = []

        # Import item references
        for imp in imports:
            for item_name in imp.items:
                if item_name:
                    references.append(
                        SymbolReference(
                            name=item_name,
                            file_path=repo_file.path,
                            location=imp.location,
                            context_symbol_id=None,
                            kind="import",
                        )
                    )

        # Best-effort call references via cached tree-sitter Language
        ts_language = self.registry.get_cached_language(language)
        if ts_language is None:
            return references

        try:
            parser = Parser(ts_language)
            source_bytes = repo_file.content.encode("utf-8")
            tree = parser.parse(source_bytes)
            root = tree.root_node
        except Exception:
            return references

        def _find_enclosing_symbol(line_1based: int) -> str | None:
            best: CodeSymbol | None = None
            for sym in symbols:
                if sym.location.start_line <= line_1based <= sym.location.end_line:
                    if best is None or (
                        (sym.location.end_line - sym.location.start_line)
                        < (best.location.end_line - best.location.start_line)
                    ):
                        best = sym
            return best.id if best is not None else None

        stack = [root]
        while stack:
            node = stack.pop()
            if node.type in _CALL_NODE_TYPES:
                callee = node.child_by_field_name("function") or node.child_by_field_name("constructor")
                if callee is not None:
                    raw_name = source_bytes[callee.start_byte : callee.end_byte].decode("utf-8", errors="replace").strip()
                    if raw_name and len(raw_name) <= 120:
                        start_line = node.start_point.row + 1
                        end_line = node.end_point.row + 1
                        references.append(
                            SymbolReference(
                                name=raw_name,
                                file_path=repo_file.path,
                                location=SourceLocation(
                                    start_line=start_line,
                                    end_line=end_line,
                                    start_column=node.start_point.column,
                                    end_column=node.end_point.column,
                                ),
                                context_symbol_id=_find_enclosing_symbol(start_line),
                                kind="call",
                            )
                        )
            stack.extend(reversed(node.children))

        return references
