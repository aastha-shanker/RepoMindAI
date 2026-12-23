import unittest
from types import SimpleNamespace
from unittest import mock

import httpx

from app.api.routes import repository as repository_route
from app.core.config import Settings
from app.main import app as fastapi_app
from app.models.code_intelligence import (
    FileAnalysis,
    ImportStatement,
    SourceLocation,
)
from app.models.repository_file import RepositoryFile
from app.services.code_intelligence_service import CodeIntelligenceService
from app.services.code_parser import CodeParser
from app.services.dependency_analyzer import DependencyAnalyzer, extract_module_specifier
from app.services.github_service import GitHubService, compute_git_blob_sha
from app.services.parser_registry import (
    GrammarUnavailableError,
    ParserRegistry,
    UnsupportedLanguageError,
)


def _repo_file(path: str, content: str, language: str = "unknown", file_type: str = "source_code") -> RepositoryFile:
    raw = content.encode("utf-8")
    return RepositoryFile(
        path=path,
        content=content,
        size=len(raw),
        sha=compute_git_blob_sha(raw),
        language=language,
        file_type=file_type,
    )


class _FakeBackend:
    def __init__(self, *, language="python", error=None, process_result=None):
        self.language = language
        self.error = error
        self.process_result = process_result
        self.get_language_calls = 0

    def detect_language(self, file_path: str, fallback_language: str | None = None) -> str | None:
        return self.language

    def get_language(self, language: str):
        self.get_language_calls += 1
        if self.error is not None:
            raise self.error
        return SimpleNamespace(name=language)

    def process(self, source: str, language: str, *, timeout_ms: int, max_source_bytes: int):
        if self.error is not None:
            raise self.error
        return self.process_result


class TestParserRegistry(unittest.TestCase):
    def test_detects_supported_languages_and_gomod_and_unknown(self):
        registry = ParserRegistry()
        self.assertEqual(registry.detect_language("src/main.py"), "python")
        self.assertEqual(registry.detect_language("src/app.js"), "javascript")
        self.assertEqual(registry.detect_language("src/app.ts"), "typescript")
        self.assertEqual(registry.detect_language("src/App.tsx"), "tsx")
        self.assertEqual(registry.detect_language("cmd/main.go"), "go")
        self.assertEqual(registry.detect_language("go.mod"), "gomod")
        self.assertIsNone(registry.detect_language("notes/file.zzunknown"))

    def test_caches_grammar_unavailable_and_unsupported(self):
        unavailable_backend = _FakeBackend(
            language="python",
            error=GrammarUnavailableError("offline"),
        )
        reg1 = ParserRegistry(backend=unavailable_backend)
        r1 = reg1.resolve("a.py")
        r2 = reg1.resolve("b.py")
        self.assertFalse(r1.available)
        self.assertEqual(r1.status, "parser_unavailable")
        self.assertEqual(r2.status, "parser_unavailable")
        self.assertEqual(unavailable_backend.get_language_calls, 1)

        unsupported_backend = _FakeBackend(
            language="madeup",
            error=UnsupportedLanguageError("not supported"),
        )
        reg2 = ParserRegistry(backend=unsupported_backend)
        r3 = reg2.resolve("a.madeup")
        self.assertFalse(r3.available)
        self.assertEqual(r3.status, "unsupported_language")


class TestCodeParserErrorHandling(unittest.TestCase):
    def test_skipped_too_large(self):
        settings = Settings(_env_file=None, parser_max_source_bytes=10)
        parser = CodeParser(registry=ParserRegistry(backend=_FakeBackend(language="python")), settings=settings)
        fa = parser.parse_file(_repo_file("big.py", "x = 123456789012345\n", language="python"))
        self.assertEqual(fa.parse_status, "skipped_too_large")
        self.assertTrue(fa.diagnostics)

    def test_parser_exception_returns_failed_status(self):
        backend = _FakeBackend(language="python")
        backend.get_language = lambda lang: SimpleNamespace(name=lang)
        backend.process = lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("boom"))
        parser = CodeParser(registry=ParserRegistry(backend=backend))
        fa = parser.parse_file(_repo_file("crash.py", "x = 1\n", language="python"))
        self.assertEqual(fa.parse_status, "failed")
        self.assertIn("RuntimeError", fa.diagnostics[0].message)

    def test_unsupported_language_returns_unsupported_status(self):
        backend = _FakeBackend(language=None)
        parser = CodeParser(registry=ParserRegistry(backend=backend))
        fa = parser.parse_file(_repo_file("notes.zzunknown", "hello\n", language="unknown", file_type="text"))
        self.assertEqual(fa.parse_status, "unsupported_language")
        self.assertEqual(fa.symbols, [])


class TestRealTreeSitterParsing(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.registry = ParserRegistry()
        cls.parser = CodeParser(registry=cls.registry)

    def _ensure_grammar(self, lang: str):
        res = self.registry.resolve(f"sample.{ {'python':'py','javascript':'js','typescript':'ts','tsx':'tsx','go':'go'}[lang] }")
        if not res.available:
            self.fail(f"Grammar not available for {lang}: {res.status} ({res.detail})")

    def test_python_symbols_methods_imports_refs_and_lines(self):
        self._ensure_grammar("python")
        code = (
            "import os\n"
            "from .utils import helper\n"
            "\n"
            "class Greeter:\n"
            "    def __init__(self, name: str):\n"
            "        self.name = name\n"
            "\n"
            "    def greet(self) -> str:\n"
            "        return helper(self.name)\n"
            "\n"
            "def standalone() -> int:\n"
            "    return 1\n"
        )
        fa = self.parser.parse_file(_repo_file("app/greeter.py", code, language="python"))
        self.assertEqual(fa.parse_status, "parsed")
        self.assertEqual(fa.language, "python")

        by_name = {s.name: s for s in fa.symbols}
        self.assertEqual(by_name["Greeter"].kind, "class")
        self.assertEqual(by_name["Greeter"].location.start_line, 4)
        self.assertEqual(by_name["__init__"].kind, "method")
        self.assertEqual(by_name["__init__"].parent_id, by_name["Greeter"].id)
        self.assertEqual(by_name["greet"].kind, "method")
        self.assertEqual(by_name["greet"].parent_name, "Greeter")
        self.assertEqual(by_name["standalone"].kind, "function")
        self.assertEqual(by_name["standalone"].location.start_line, 11)
        self.assertIsNotNone(by_name["greet"].snippet)

        modules = {i.module for i in fa.imports}
        self.assertEqual(modules, {"os", ".utils"})
        rel_imp = next(i for i in fa.imports if i.module == ".utils")
        self.assertTrue(rel_imp.is_relative)

        call_names = {r.name for r in fa.references if r.kind == "call"}
        self.assertIn("helper", call_names)

    def test_javascript_parsing(self):
        self._ensure_grammar("javascript")
        code = (
            'import path from "path";\n'
            'import { helper } from "./utils";\n'
            "export class App {\n"
            '  run() { return helper(path.join("a", "b")); }\n'
            "}\n"
            "export function main() { return new App().run(); }\n"
        )
        fa = self.parser.parse_file(_repo_file("web/app.js", code, language="javascript"))
        self.assertEqual(fa.parse_status, "parsed")
        by_name = {s.name: s for s in fa.symbols}
        self.assertEqual(by_name["App"].kind, "class")
        self.assertEqual(by_name["run"].kind, "method")
        self.assertEqual(by_name["main"].kind, "function")
        self.assertEqual({i.module for i in fa.imports}, {"path", "./utils"})
        self.assertEqual({e.name for e in fa.exports}, {"App", "main"})

    def test_typescript_parsing(self):
        self._ensure_grammar("typescript")
        code = (
            'import type { User } from "./models";\n'
            "export interface Service {\n"
            "  fetch(id: string): Promise<User>;\n"
            "}\n"
            "export class UserService implements Service {\n"
            "  async fetch(id: string): Promise<User> { return { id }; }\n"
            "}\n"
        )
        fa = self.parser.parse_file(_repo_file("src/service.ts", code, language="typescript"))
        self.assertEqual(fa.parse_status, "parsed")
        by_name = {s.name: s for s in fa.symbols}
        self.assertEqual(by_name["Service"].kind, "interface")
        self.assertEqual(by_name["UserService"].kind, "class")
        self.assertEqual(by_name["fetch"].kind, "method")
        self.assertEqual({i.module for i in fa.imports}, {"./models"})
        self.assertEqual({e.name for e in fa.exports}, {"Service", "UserService"})

    def test_tsx_parsing(self):
        self._ensure_grammar("tsx")
        code = (
            'import React from "react";\n'
            'import { Button } from "./Button";\n'
            "export function App() {\n"
            '  return <Button label="Go" />;\n'
            "}\n"
        )
        fa = self.parser.parse_file(_repo_file("src/App.tsx", code, language="tsx"))
        self.assertEqual(fa.parse_status, "parsed")
        self.assertIn("App", {s.name for s in fa.symbols})
        self.assertEqual({i.module for i in fa.imports}, {"react", "./Button"})
        self.assertEqual({e.name for e in fa.exports}, {"App"})

    def test_go_parsing(self):
        self._ensure_grammar("go")
        code = (
            "package main\n\n"
            "import (\n"
            '    "fmt"\n'
            '    "example.com/app/internal/util"\n'
            ")\n\n"
            "type Server struct {\n"
            "    Name string\n"
            "}\n\n"
            "func (s *Server) Start() {\n"
            "    fmt.Println(util.Format(s.Name))\n"
            "}\n\n"
            "func main() {}\n"
        )
        fa = self.parser.parse_file(_repo_file("cmd/main.go", code, language="go"))
        self.assertEqual(fa.parse_status, "parsed")
        by_name = {s.name: s for s in fa.symbols}
        self.assertEqual(by_name["Start"].kind, "method")
        self.assertEqual(by_name["main"].kind, "function")
        self.assertEqual({i.module for i in fa.imports}, {"fmt", "example.com/app/internal/util"})

    def test_malformed_python_returns_partial_with_error_diagnostic(self):
        self._ensure_grammar("python")
        bad_code = "def broken(:\n    return 1\n"
        fa = self.parser.parse_file(_repo_file("bad.py", bad_code, language="python"))
        self.assertEqual(fa.parse_status, "partial")
        self.assertTrue(any(d.severity == "error" for d in fa.diagnostics))
        self.assertTrue(any(s.name == "broken" for s in fa.symbols))


class TestDependencyAnalyzer(unittest.TestCase):
    def test_extract_module_specifier_variants(self):
        self.assertEqual(extract_module_specifier("import os", "python"), ("os", False))
        self.assertEqual(extract_module_specifier("from .utils import helper", "python"), (".utils", True))
        self.assertEqual(extract_module_specifier('import { x } from "./mod";', "typescript"), ("./mod", True))
        self.assertEqual(extract_module_specifier('"fmt"', "go"), ("fmt", False))

    def test_classifies_internal_external_and_unresolved(self):
        loc = SourceLocation(start_line=1, end_line=1)
        analyses = [
            FileAnalysis(
                file_path="app/main.py",
                file_sha="1" * 40,
                language="python",
                file_type="source_code",
                parse_status="parsed",
                imports=[
                    ImportStatement(file_path="app/main.py", source="from .utils import helper", module=".utils", is_relative=True, location=loc),
                    ImportStatement(file_path="app/main.py", source="from .missing import x", module=".missing", is_relative=True, location=loc),
                    ImportStatement(file_path="app/main.py", source="import os", module="os", is_relative=False, location=loc),
                ],
            ),
            FileAnalysis(
                file_path="app/utils.py",
                file_sha="2" * 40,
                language="python",
                file_type="source_code",
                parse_status="parsed",
            ),
            FileAnalysis(
                file_path="web/index.ts",
                file_sha="3" * 40,
                language="typescript",
                file_type="source_code",
                parse_status="parsed",
                imports=[
                    ImportStatement(file_path="web/index.ts", source='import { UI } from "./ui";', module="./ui", is_relative=True, location=loc),
                    ImportStatement(file_path="web/index.ts", source='import React from "react";', module="react", is_relative=False, location=loc),
                ],
            ),
            FileAnalysis(
                file_path="web/ui/index.ts",
                file_sha="4" * 40,
                language="typescript",
                file_type="source_code",
                parse_status="parsed",
            ),
            FileAnalysis(
                file_path="cmd/main.go",
                file_sha="5" * 40,
                language="go",
                file_type="source_code",
                parse_status="parsed",
                imports=[
                    ImportStatement(file_path="cmd/main.go", source='"example.com/repo/internal/util"', module="example.com/repo/internal/util", is_relative=False, location=loc),
                    ImportStatement(file_path="cmd/main.go", source='"fmt"', module="fmt", is_relative=False, location=loc),
                ],
            ),
            FileAnalysis(
                file_path="internal/util/util.go",
                file_sha="6" * 40,
                language="go",
                file_type="source_code",
                parse_status="parsed",
            ),
        ]

        deps = DependencyAnalyzer().analyze(analyses)
        by_key = {(d.source_path, d.module): d for d in deps}

        self.assertEqual(by_key[("app/main.py", ".utils")].classification, "internal")
        self.assertEqual(by_key[("app/main.py", ".utils")].resolved_path, "app/utils.py")
        self.assertEqual(by_key[("app/main.py", ".missing")].classification, "unresolved")
        self.assertEqual(by_key[("app/main.py", "os")].classification, "external")
        self.assertEqual(by_key[("web/index.ts", "./ui")].classification, "internal")
        self.assertEqual(by_key[("web/index.ts", "./ui")].resolved_path, "web/ui/index.ts")
        self.assertEqual(by_key[("web/index.ts", "react")].classification, "external")
        self.assertEqual(by_key[("cmd/main.go", "example.com/repo/internal/util")].classification, "internal")
        self.assertEqual(by_key[("cmd/main.go", "example.com/repo/internal/util")].resolved_path, "internal/util/util.go")
        self.assertEqual(by_key[("cmd/main.go", "fmt")].classification, "external")


class TestCodeIntelligenceServiceAndRoute(unittest.IsolatedAsyncioTestCase):
    def test_service_orchestrates_and_reconciles_counts(self):
        files = [
            _repo_file("app/main.py", "from .utils import run\n\ndef start():\n    return run()\n", language="python"),
            _repo_file("app/utils.py", "def run():\n    return 42\n", language="python"),
            _repo_file("bad.py", "def oops(:\n    pass\n", language="python"),
            _repo_file("notes.zzunknown", "plain text\n", language="unknown", file_type="text"),
        ]
        result = CodeIntelligenceService().analyze_repository(
            repository="acme/demo",
            files=files,
            commit_sha="1" * 40,
            tree_sha="2" * 40,
        )
        self.assertEqual(result.total_files_analyzed, 4)
        self.assertEqual(
            result.total_files_analyzed,
            result.parsed_files + result.partial_files + result.unsupported_files + result.failed_files,
        )
        self.assertEqual(result.parsed_files, 2)
        self.assertEqual(result.partial_files, 1)
        self.assertEqual(result.unsupported_files, 1)
        self.assertEqual(result.failed_files, 0)
        self.assertEqual(result.internal_dependencies, 1)

    async def test_structure_endpoint_returns_repository_analysis(self):
        commit_sha = "1" * 40
        tree_sha = "2" * 40
        main_py = b"from .utils import run\n\ndef start():\n    return run()\n"
        utils_py = b"def run():\n    return 1\n"
        main_sha = compute_git_blob_sha(main_py)
        utils_sha = compute_git_blob_sha(utils_py)

        def handler(request: httpx.Request) -> httpx.Response:
            url = str(request.url)
            if url == "https://api.github.com/repos/acme/demo":
                return httpx.Response(
                    200,
                    json={
                        "full_name": "acme/demo",
                        "description": "Demo",
                        "language": "Python",
                        "stargazers_count": 3,
                        "default_branch": "main",
                    },
                )
            if url == "https://api.github.com/repos/acme/demo/branches/main":
                return httpx.Response(
                    200,
                    json={"commit": {"sha": commit_sha, "commit": {"tree": {"sha": tree_sha}}}},
                )
            if url == f"https://api.github.com/repos/acme/demo/git/trees/{tree_sha}?recursive=1":
                return httpx.Response(
                    200,
                    json={
                        "sha": tree_sha,
                        "truncated": False,
                        "tree": [
                            {"path": "app/main.py", "type": "blob", "size": len(main_py), "sha": main_sha},
                            {"path": "app/utils.py", "type": "blob", "size": len(utils_py), "sha": utils_sha},
                        ],
                    },
                )
            if url.endswith("/app/main.py"):
                return httpx.Response(200, content=main_py)
            if url.endswith("/app/utils.py"):
                return httpx.Response(200, content=utils_py)
            return httpx.Response(404)

        mock_gh = GitHubService(
            settings=Settings(_env_file=None),
            transport=httpx.MockTransport(handler),
        )
        transport = httpx.ASGITransport(app=fastapi_app)
        with mock.patch.object(repository_route, "github_service", mock_gh):
            async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
                response = await client.post(
                    "/api/repository/structure",
                    json={"url": "https://github.com/acme/demo"},
                )

        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["repository"], "acme/demo")
        self.assertEqual(data["commit_sha"], commit_sha)
        self.assertEqual(data["tree_sha"], tree_sha)
        self.assertEqual(data["parsed_files"], 2)
        self.assertEqual(data["internal_dependencies"], 1)
        self.assertGreaterEqual(data["total_symbols"], 2)

    async def test_structure_endpoint_truncated_tree_returns_422(self):
        commit_sha = "1" * 40
        tree_sha = "2" * 40

        def handler(request: httpx.Request) -> httpx.Response:
            url = str(request.url)
            if url == "https://api.github.com/repos/acme/demo":
                return httpx.Response(
                    200,
                    json={
                        "full_name": "acme/demo",
                        "description": "Demo",
                        "language": "Python",
                        "stargazers_count": 3,
                        "default_branch": "main",
                    },
                )
            if url == "https://api.github.com/repos/acme/demo/branches/main":
                return httpx.Response(
                    200,
                    json={"commit": {"sha": commit_sha, "commit": {"tree": {"sha": tree_sha}}}},
                )
            return httpx.Response(200, json={"sha": tree_sha, "truncated": True, "tree": []})

        mock_gh = GitHubService(
            settings=Settings(_env_file=None),
            transport=httpx.MockTransport(handler),
        )
        transport = httpx.ASGITransport(app=fastapi_app)
        with mock.patch.object(repository_route, "github_service", mock_gh):
            async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
                response = await client.post(
                    "/api/repository/structure",
                    json={"url": "https://github.com/acme/demo"},
                )
        self.assertEqual(response.status_code, 422)
        self.assertTrue(response.json()["detail"]["truncated"])


if __name__ == "__main__":
    unittest.main()
