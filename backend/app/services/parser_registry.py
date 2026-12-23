from dataclasses import dataclass
from typing import Any, Protocol

import tree_sitter_language_pack as tslp


class ParserBackend(Protocol):
    """Extensible protocol for structural parsing backends."""

    def detect_language(self, file_path: str, fallback_language: str | None = None) -> str | None: ...

    def get_language(self, language: str) -> Any: ...

    def process(self, source: str, language: str, *, timeout_ms: int, max_source_bytes: int) -> Any: ...


class GrammarUnavailableError(Exception):
    """Raised when a language grammar cannot be loaded (e.g., offline or missing)."""


class UnsupportedLanguageError(Exception):
    """Raised when no parser language can be resolved for a file."""


class TreeSitterLanguagePackBackend:
    """Default backend powered by tree-sitter-language-pack==2.2.0."""

    def detect_language(self, file_path: str, fallback_language: str | None = None) -> str | None:
        detected = tslp.detect_language_from_path(file_path)
        if detected:
            return detected.lower()
        if fallback_language and fallback_language.lower() not in {"unknown", "text", ""}:
            return fallback_language.lower()
        return None

    def get_language(self, language: str) -> Any:
        try:
            return tslp.get_language(language)
        except (tslp.LanguageNotFoundError, LookupError) as error:
            raise UnsupportedLanguageError(f"Unsupported language: {language}") from error
        except (tslp.DownloadError, tslp.CacheMissError, tslp.DynamicLoadError, OSError) as error:
            raise GrammarUnavailableError(f"Grammar unavailable for '{language}': {error}") from error

    def process(self, source: str, language: str, *, timeout_ms: int, max_source_bytes: int) -> Any:
        config = tslp.ProcessConfig(
            language=language,
            parse_timeout_ms=timeout_ms,
            max_source_bytes=max_source_bytes,
        )
        try:
            return tslp.process(source, config)
        except tslp.LanguageNotFoundError as error:
            raise UnsupportedLanguageError(f"Unsupported language: {language}") from error
        except (tslp.DownloadError, tslp.CacheMissError, tslp.DynamicLoadError, OSError) as error:
            raise GrammarUnavailableError(f"Grammar unavailable for '{language}': {error}") from error


@dataclass(frozen=True)
class ParserResolution:
    """Outcome of resolving a parser language for a repository file."""

    language: str | None
    available: bool
    status: str  # "ready", "unsupported_language", "parser_unavailable"
    detail: str | None = None


class ParserRegistry:
    """Language-agnostic, extensible registry for parser selection and caching.

    Does not maintain a hardcoded programming-language eligibility allowlist.
    """

    def __init__(self, backend: ParserBackend | None = None):
        self.backend = backend or TreeSitterLanguagePackBackend()
        self._language_cache: dict[str, Any] = {}
        self._unavailable_cache: dict[str, tuple[str, str]] = {}

    def detect_language(self, file_path: str, fallback_language: str | None = None) -> str | None:
        return self.backend.detect_language(file_path, fallback_language=fallback_language)

    def resolve(self, file_path: str, fallback_language: str | None = None) -> ParserResolution:
        language = self.detect_language(file_path, fallback_language=fallback_language)
        if not language:
            return ParserResolution(
                language=None,
                available=False,
                status="unsupported_language",
                detail="No language detected for file path.",
            )

        if language in self._language_cache:
            return ParserResolution(language=language, available=True, status="ready")

        if language in self._unavailable_cache:
            status, detail = self._unavailable_cache[language]
            return ParserResolution(language=language, available=False, status=status, detail=detail)

        try:
            loaded = self.backend.get_language(language)
            self._language_cache[language] = loaded
            return ParserResolution(language=language, available=True, status="ready")
        except UnsupportedLanguageError as error:
            self._unavailable_cache[language] = ("unsupported_language", str(error))
            return ParserResolution(
                language=language,
                available=False,
                status="unsupported_language",
                detail=str(error),
            )
        except GrammarUnavailableError as error:
            self._unavailable_cache[language] = ("parser_unavailable", str(error))
            return ParserResolution(
                language=language,
                available=False,
                status="parser_unavailable",
                detail=str(error),
            )

    def get_cached_language(self, language: str) -> Any | None:
        return self._language_cache.get(language)
