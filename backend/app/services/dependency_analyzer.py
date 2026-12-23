import posixpath
import re
from pathlib import PurePosixPath

from app.models.code_intelligence import FileAnalysis, FileDependency, ImportStatement


_JS_FROM_RE = re.compile(r"""\bfrom\s+['"]([^'"]+)['"]""")
_JS_REQUIRE_RE = re.compile(r"""\brequire\(\s*['"]([^'"]+)['"]\s*\)""")
_JS_SIDE_EFFECT_IMPORT_RE = re.compile(r"""^\s*import\s+['"]([^'"]+)['"]""")
_PY_FROM_RE = re.compile(r"""^\s*from\s+(\.+[\w.]*|[\w.]+)\s+import\b""")
_PY_IMPORT_RE = re.compile(r"""^\s*import\s+([\w.]+)""")
_QUOTED_RE = re.compile(r"""^\s*['"]([^'"]+)['"]\s*$""")


def extract_module_specifier(raw_source: str, language: str) -> tuple[str | None, bool]:
    """Extract a normalized module specifier and relative flag from a raw import string."""
    text = raw_source.strip()
    if not text:
        return None, False

    lang = (language or "").lower()

    if lang == "python":
        m = _PY_FROM_RE.match(text)
        if m:
            mod = m.group(1)
            return mod, mod.startswith(".")
        m = _PY_IMPORT_RE.match(text)
        if m:
            mod = m.group(1)
            return mod, mod.startswith(".")

    if lang in {"javascript", "typescript", "tsx", "jsx"}:
        for regex in (_JS_FROM_RE, _JS_REQUIRE_RE, _JS_SIDE_EFFECT_IMPORT_RE):
            m = regex.search(text)
            if m:
                mod = m.group(1)
                return mod, mod.startswith(".")

    if lang == "go":
        m = _QUOTED_RE.match(text)
        if m:
            mod = m.group(1)
            return mod, mod.startswith(".")

    # Generic fallbacks for other languages
    for regex in (_QUOTED_RE, _JS_FROM_RE, _PY_FROM_RE, _PY_IMPORT_RE):
        m = regex.search(text)
        if m:
            mod = m.group(1)
            return mod, mod.startswith(".")

    return text, text.startswith(".")


class DependencyAnalyzer:
    """Resolves import statements against a repository snapshot's file paths."""

    _JS_EXTENSIONS = (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs")

    def analyze(self, file_analyses: list[FileAnalysis]) -> list[FileDependency]:
        file_paths = {fa.file_path.replace("\\", "/").lstrip("./") for fa in file_analyses}
        go_dir_index: dict[str, list[str]] = {}
        for path in file_paths:
            if path.endswith(".go"):
                parent = posixpath.dirname(path)
                go_dir_index.setdefault(parent, []).append(path)

        dependencies: list[FileDependency] = []

        for fa in file_analyses:
            for imp in fa.imports:
                module = imp.module
                if module is None:
                    module, _ = extract_module_specifier(imp.source, fa.language)

                if not module:
                    dependencies.append(
                        FileDependency(
                            source_path=fa.file_path,
                            import_source=imp.source,
                            module=None,
                            resolved_path=None,
                            classification="unresolved",
                            items=imp.items,
                            location=imp.location,
                        )
                    )
                    continue

                resolved, classification = self._resolve_import(
                    source_path=fa.file_path,
                    language=fa.language,
                    module=module,
                    is_relative=imp.is_relative or module.startswith("."),
                    file_paths=file_paths,
                    go_dir_index=go_dir_index,
                )

                dependencies.append(
                    FileDependency(
                        source_path=fa.file_path,
                        import_source=imp.source,
                        module=module,
                        resolved_path=resolved,
                        classification=classification,
                        items=imp.items,
                        location=imp.location,
                    )
                )

        return dependencies

    def _resolve_import(
        self,
        *,
        source_path: str,
        language: str,
        module: str,
        is_relative: bool,
        file_paths: set[str],
        go_dir_index: dict[str, list[str]],
    ) -> tuple[str | None, str]:
        source_dir = posixpath.dirname(source_path.replace("\\", "/"))
        lang = (language or "").lower()

        if lang == "python":
            return self._resolve_python(source_dir, module, is_relative, file_paths)

        if lang in {"javascript", "typescript", "tsx", "jsx"}:
            return self._resolve_js_ts(source_dir, module, is_relative, file_paths)

        if lang == "go":
            return self._resolve_go(module, go_dir_index)

        # Generic relative path resolution for any other language
        if is_relative:
            candidate = posixpath.normpath(posixpath.join(source_dir, module))
            if candidate in file_paths:
                return candidate, "internal"
            return None, "unresolved"

        return None, "external"

    def _resolve_python(
        self,
        source_dir: str,
        module: str,
        is_relative: bool,
        file_paths: set[str],
    ) -> tuple[str | None, str]:
        if is_relative:
            dot_count = len(module) - len(module.lstrip("."))
            remainder = module.lstrip(".")
            base = source_dir
            for _ in range(max(0, dot_count - 1)):
                base = posixpath.dirname(base)
            rel_path = remainder.replace(".", "/") if remainder else ""
            target = posixpath.normpath(posixpath.join(base, rel_path)) if rel_path else base
            for candidate in (f"{target}.py", f"{target}/__init__.py", target):
                normalized = candidate.strip("/")
                if normalized in file_paths:
                    return normalized, "internal"
            return None, "unresolved"

        mod_path = module.replace(".", "/")
        for candidate in (
            f"{mod_path}.py",
            f"{mod_path}/__init__.py",
            f"src/{mod_path}.py",
            f"src/{mod_path}/__init__.py",
        ):
            if candidate in file_paths:
                return candidate, "internal"
        return None, "external"

    def _resolve_js_ts(
        self,
        source_dir: str,
        module: str,
        is_relative: bool,
        file_paths: set[str],
    ) -> tuple[str | None, str]:
        if not is_relative:
            return None, "external"

        base = posixpath.normpath(posixpath.join(source_dir, module)).lstrip("./")
        candidates = [base]
        suffix = PurePosixPath(base).suffix
        if not suffix:
            for ext in self._JS_EXTENSIONS:
                candidates.append(f"{base}{ext}")
            for ext in self._JS_EXTENSIONS:
                candidates.append(f"{base}/index{ext}")

        for candidate in candidates:
            if candidate in file_paths:
                return candidate, "internal"
        return None, "unresolved"

    def _resolve_go(
        self,
        module: str,
        go_dir_index: dict[str, list[str]],
    ) -> tuple[str | None, str]:
        # Match longest directory suffix against ingested Go packages
        parts = module.strip("/").split("/")
        for i in range(len(parts)):
            suffix = "/".join(parts[i:])
            if suffix in go_dir_index:
                return sorted(go_dir_index[suffix])[0], "internal"
        return None, "external"
