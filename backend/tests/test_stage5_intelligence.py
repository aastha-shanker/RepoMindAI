import os
import tempfile
import unittest
from unittest import mock

import httpx

from app.api.routes import query as query_route
from app.api.routes import repository as repository_route
from app.core.config import Settings
from app.main import app as fastapi_app
from app.models.code_chunk import PersistedDependencyEdge, SearchFilters
from app.models.repository_file import RepositoryFile
from app.repositories.chunk_store import ChunkStore
from app.services.answer_service import AnswerService
from app.services.chunking_service import ChunkingService
from app.services.code_intelligence_service import CodeIntelligenceService
from app.services.commit_diff_service import CommitDiffService, SnapshotNotFoundError
from app.services.dependency_graph import DependencyGraph
from app.services.github_service import GitHubService, compute_git_blob_sha
from app.services.retrieval_service import RetrievalService, extract_query_symbols


def _repo_file(path: str, content: str, language: str = "python") -> RepositoryFile:
    raw = content.encode("utf-8")
    return RepositoryFile(
        path=path,
        content=content,
        size=len(raw),
        sha=compute_git_blob_sha(raw),
        language=language,
        file_type="source_code",
    )


class _KeywordEmbedder:
    model_name = "mock-embed-v5"

    @staticmethod
    def _vec(text: str) -> list[float]:
        low = text.lower()
        return [
            1.0 if ("route" in low or "endpoint" in low or "handle_login" in low) else 0.0,
            1.0 if ("auth" in low or "authenticate" in low or "login" in low) else 0.0,
            1.0 if ("token" in low or "validate_token" in low) else 0.0,
            0.05,
        ]

    async def embed_texts(self, texts: list[str]) -> list[list[float]]:
        return [self._vec(t) for t in texts]


class _StubLLM:
    model_name = "mock-gemini-v5"

    def __init__(self, reply: str = "Combined answer [app/service.py:1-6] -> [app/utils.py:1-2]."):
        self.reply = reply
        self.last_user_prompt: str | None = None

    async def generate(self, *, system_prompt: str, user_prompt: str) -> str:
        self.last_user_prompt = user_prompt
        return self.reply


class TestDependencyGraph(unittest.TestCase):
    def _edge(self, src: str, dst: str | None, cls: str = "internal", items=None) -> PersistedDependencyEdge:
        return PersistedDependencyEdge(
            repository="acme/demo",
            commit_sha="1" * 40,
            source_path=src,
            import_source=f"import {dst or 'ext'}",
            module=dst or "ext",
            resolved_path=dst,
            classification=cls,
            items=items or [],
            start_line=1,
            end_line=1,
        )

    def test_outgoing_incoming_cycle_safety_and_external_filtering(self):
        edges = [
            self._edge("a.py", "b.py", items=["helper"]),
            self._edge("b.py", "c.py"),
            self._edge("c.py", "a.py"),  # cycle
            self._edge("a.py", None, cls="external"),
            self._edge("a.py", None, cls="unresolved"),
        ]
        graph = DependencyGraph(edges)

        out1 = graph.outgoing_dependencies("a.py", max_hops=1)
        self.assertEqual([n.file_path for n in out1], ["b.py"])
        self.assertEqual(out1[0].imported_items, ("helper",))

        out2 = graph.outgoing_dependencies("a.py", max_hops=2)
        self.assertEqual({n.file_path for n in out2}, {"b.py", "c.py"})

        inc1 = graph.incoming_dependents("b.py", max_hops=1)
        self.assertEqual([n.file_path for n in inc1], ["a.py"])

        expanded = graph.expand_seed_files(["b.py"], max_hops=1, max_neighbors=5)
        self.assertEqual({n.file_path for n in expanded}, {"a.py", "c.py"})

    def test_python_src_layout_absolute_import_resolution(self):
        files = [
            _repo_file("docs/conf.py", "import requests\nfrom requests.sessions import Session\n"),
            _repo_file("src/requests/__init__.py", "from .sessions import Session\n"),
            _repo_file("src/requests/sessions.py", "class Session:\n    pass\n"),
        ]
        analysis = CodeIntelligenceService().analyze_repository(
            repository="psf/requests",
            files=files,
            commit_sha="1" * 40,
        )
        by_key = {(d.source_path, d.module): d for d in analysis.dependencies}
        self.assertEqual(by_key[("docs/conf.py", "requests")].classification, "internal")
        self.assertEqual(by_key[("docs/conf.py", "requests")].resolved_path, "src/requests/__init__.py")
        self.assertEqual(by_key[("docs/conf.py", "requests.sessions")].classification, "internal")
        self.assertEqual(by_key[("docs/conf.py", "requests.sessions")].resolved_path, "src/requests/sessions.py")
        self.assertEqual(by_key[("src/requests/__init__.py", ".sessions")].classification, "internal")
        self.assertEqual(by_key[("src/requests/__init__.py", ".sessions")].resolved_path, "src/requests/sessions.py")


class TestStage5RetrievalCommitDiffAndAPI(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        fastapi_app.state.rate_limiter.reset()
        self._tmpdir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self._tmpdir.name, "stage5.db")
        self.store = ChunkStore(db_path=self.db_path)
        self.embedder = _KeywordEmbedder()
        self.retrieval = RetrievalService(chunk_store=self.store, embedding_provider=self.embedder)
        self.llm = _StubLLM()
        self.answer_svc = AnswerService(retrieval_service=self.retrieval, llm_provider=self.llm)

    def tearDown(self):
        self._tmpdir.cleanup()

    async def _index_fixture_snapshot(self, repo: str, commit_sha: str, files: list[RepositoryFile]) -> None:
        analysis = CodeIntelligenceService().analyze_repository(
            repository=repo,
            files=files,
            commit_sha=commit_sha,
            tree_sha="t" + commit_sha[1:],
        )
        chunks = ChunkingService().chunk_repository(analysis=analysis, files=files)
        vecs = await self.embedder.embed_texts([c.content for c in chunks])
        refs = [ref for fa in analysis.files for ref in fa.references]
        self.store.upsert_repository_chunks(
            repository=repo,
            commit_sha=commit_sha,
            tree_sha="t" + commit_sha[1:],
            chunks=chunks,
            embeddings=vecs,
            embedding_model=self.embedder.model_name,
            dependencies=analysis.dependencies,
            references=refs,
        )

    async def test_dependency_symbol_and_context_expansion_with_commit_isolation(self):
        v1 = "1" * 40
        v2 = "2" * 40
        files_v1 = [
            _repo_file(
                "app/routes.py",
                "from .service import AuthManager\n\ndef handle_login(token):\n    return AuthManager().authenticate(token)\n",
            ),
            _repo_file(
                "app/service.py",
                "from .utils import validate_token\n\nclass AuthManager:\n    def authenticate(self, token):\n        return validate_token(token)\n",
            ),
            _repo_file(
                "app/utils.py",
                "def validate_token(token):\n    return len(token) > 3\n",
            ),
        ]
        files_v2 = [
            _repo_file(
                "app/utils.py",
                "def validate_token(token):\n    return token.startswith('tok_')\n",
            ),
        ]

        await self._index_fixture_snapshot("acme/demo", v1, files_v1)
        await self._index_fixture_snapshot("acme/demo", v2, files_v2)

        # Idempotency check: re-indexing v1 must not duplicate dependency edges
        deps_before = len(self.store.get_dependencies("acme/demo", v1))
        await self._index_fixture_snapshot("acme/demo", v1, files_v1)
        deps_after = len(self.store.get_dependencies("acme/demo", v1))
        self.assertEqual(deps_before, deps_after)
        self.assertGreater(deps_after, 0)

        # Default search (expansion off) returns only semantic hits (hop_distance=0)
        base = await self.retrieval.search(
            query="authenticate",
            filters=SearchFilters(repository="acme/demo", commit_sha=v1),
            top_k=1,
        )
        self.assertEqual(base.expanded_chunks, 0)
        self.assertTrue(all(r.hop_distance == 0 for r in base.results))

        # Dependency-aware expansion adds imported/importing files from v1 ONLY
        dep_res = await self.retrieval.search(
            query="authenticate",
            filters=SearchFilters(repository="acme/demo", commit_sha=v1),
            top_k=1,
            expand_dependencies=True,
            expand_context=True,
            max_dependency_hops=1,
            max_expanded_chunks=4,
        )
        self.assertGreater(dep_res.expanded_chunks, 0)
        self.assertTrue(all(r.commit_sha == v1 for r in dep_res.results))
        paths = {r.file_path for r in dep_res.results}
        self.assertIn("app/service.py", paths)
        self.assertTrue("app/utils.py" in paths or "app/routes.py" in paths)

        # Symbol-aware extraction & search
        self.assertIn("validate_token", extract_query_symbols("Where is validate_token defined?"))
        sym_res = await self.retrieval.search(
            query="Where is validate_token defined?",
            filters=SearchFilters(repository="acme/demo", commit_sha=v1),
            top_k=1,
            symbol_aware=True,
            max_expanded_chunks=2,
        )
        self.assertIn("validate_token", sym_res.matched_symbols)

        # Cross-file grounded AnswerService includes relation metadata in prompt and citations
        ans = await self.answer_svc.answer(
            question="How does authenticate interact with helpers?",
            filters=SearchFilters(repository="acme/demo", commit_sha=v1),
            top_k=1,
            expand_dependencies=True,
            max_dependency_hops=1,
            max_expanded_chunks=3,
        )
        self.assertTrue(ans.grounded)
        self.assertIn("<evidence>", self.llm.last_user_prompt)
        self.assertIn("source=dependency", self.llm.last_user_prompt)
        self.assertTrue(any(c.retrieval_source == "dependency" for c in ans.citations))

    async def test_commit_comparison_and_impact_analysis(self):
        base_sha = "a" * 40
        target_sha = "b" * 40
        base_files = [
            _repo_file("app/routes.py", "from .service import run\n\ndef endpoint():\n    return run()\n"),
            _repo_file("app/service.py", "from .utils import helper\n\ndef run():\n    return helper()\n"),
            _repo_file("app/utils.py", "def helper():\n    return 1\n"),
            _repo_file("app/old.py", "def deprecated():\n    return 0\n"),
        ]
        target_files = [
            _repo_file("app/routes.py", "from .service import run\n\ndef endpoint():\n    return run()\n"),
            _repo_file("app/service.py", "from .utils import helper\n\ndef run():\n    return helper()\n"),
            _repo_file("app/utils.py", "def helper():\n    return 2\n\ndef extra():\n    return 3\n"),
            _repo_file("app/new_mod.py", "def fresh():\n    return 9\n"),
        ]
        await self._index_fixture_snapshot("acme/demo", base_sha, base_files)
        await self._index_fixture_snapshot("acme/demo", target_sha, target_files)

        diff_svc = CommitDiffService(self.store)
        report = diff_svc.compare_snapshots(
            repository="acme/demo",
            base_commit_sha=base_sha,
            target_commit_sha=target_sha,
            max_impact_hops=2,
        )
        self.assertEqual([f.file_path for f in report.added_files], ["app/new_mod.py"])
        self.assertEqual([f.file_path for f in report.removed_files], ["app/old.py"])
        self.assertEqual([f.file_path for f in report.modified_files], ["app/utils.py"])
        self.assertEqual(report.unchanged_files, 2)

        sym_changes = {s.symbol_name: s.change_type for s in report.modified_files[0].symbol_changes}
        self.assertEqual(sym_changes["helper"], "modified")
        self.assertEqual(sym_changes["extra"], "added")

        impacted_paths = {f.file_path for f in report.impacted_files}
        self.assertIn("app/service.py", impacted_paths)
        self.assertIn("app/routes.py", impacted_paths)

        with self.assertRaises(SnapshotNotFoundError):
            diff_svc.compare_snapshots(
                repository="acme/demo",
                base_commit_sha="f" * 40,
                target_commit_sha=target_sha,
            )

    async def test_stage5_endpoints_snapshots_dependencies_compare_and_search(self):
        base_sha = "a" * 40
        target_sha = "b" * 40
        base_files = [
            _repo_file("app/main.py", "from .util import ping\n\ndef start():\n    return ping()\n"),
            _repo_file("app/util.py", "def ping():\n    return 'pong'\n"),
        ]
        target_files = [
            _repo_file("app/main.py", "from .util import ping\n\ndef start():\n    return ping()\n"),
            _repo_file("app/util.py", "def ping():\n    return 'pong2'\n"),
        ]
        await self._index_fixture_snapshot("acme/demo", base_sha, base_files)
        await self._index_fixture_snapshot("acme/demo", target_sha, target_files)

        transport = httpx.ASGITransport(app=fastapi_app)
        with (
            mock.patch.object(query_route, "chunk_store", self.store),
            mock.patch.object(query_route, "retrieval_service", self.retrieval),
            mock.patch.object(query_route, "answer_service", self.answer_svc),
        ):
            async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
                snaps = await client.get("/api/repository/snapshots", params={"repository": "acme/demo"})
                self.assertEqual(snaps.status_code, 200)
                self.assertEqual(len(snaps.json()["snapshots"]), 2)

                deps = await client.get(
                    "/api/repository/dependencies",
                    params={"repository": "acme/demo", "commit_sha": base_sha},
                )
                self.assertEqual(deps.status_code, 200)
                self.assertGreaterEqual(deps.json()["internal_dependencies"], 1)

                missing_deps = await client.get(
                    "/api/repository/dependencies",
                    params={"repository": "acme/demo", "commit_sha": "9" * 40},
                )
                self.assertEqual(missing_deps.status_code, 404)

                cmp_resp = await client.post(
                    "/api/repository/compare",
                    json={
                        "repository": "acme/demo",
                        "base_commit_sha": base_sha,
                        "target_commit_sha": target_sha,
                    },
                )
                self.assertEqual(cmp_resp.status_code, 200)
                self.assertEqual(len(cmp_resp.json()["modified_files"]), 1)
                self.assertEqual(cmp_resp.json()["impacted_files"][0]["file_path"], "app/main.py")

                search = await client.post(
                    "/api/query/search",
                    json={
                        "query": "start ping",
                        "repository": "acme/demo",
                        "commit_sha": base_sha,
                        "expand_dependencies": True,
                        "symbol_aware": True,
                    },
                )
                self.assertEqual(search.status_code, 200)
                self.assertGreaterEqual(len(search.json()["results"]), 1)

    async def test_index_specific_older_commit_preserves_existing_and_compares(self):
        head_sha = "1" * 40
        head_tree = "2" * 40
        old_short = "abcdef1"
        old_sha = "abcdef1" + "0" * 33
        old_tree = "3" * 40

        head_main = b"from .util import ping\n\ndef start():\n    return ping()\n"
        head_util = b"def ping():\n    return 'v2'\n\ndef added_fn():\n    return 2\n"
        old_main = b"from .util import ping\n\ndef start():\n    return ping()\n"
        old_util = b"def ping():\n    return 'v1'\n"

        def handler(request: httpx.Request) -> httpx.Response:
            url = str(request.url)
            if url == "https://api.github.com/repos/acme/demo":
                return httpx.Response(
                    200,
                    json={
                        "full_name": "acme/demo",
                        "description": "Demo",
                        "language": "Python",
                        "stargazers_count": 1,
                        "default_branch": "main",
                    },
                )
            if url == "https://api.github.com/repos/acme/demo/branches/main":
                return httpx.Response(
                    200,
                    json={"commit": {"sha": head_sha, "commit": {"tree": {"sha": head_tree}}}},
                )
            if url == f"https://api.github.com/repos/acme/demo/commits/{old_short}":
                return httpx.Response(
                    200,
                    json={"sha": old_sha, "commit": {"tree": {"sha": old_tree}}},
                )
            if url == "https://api.github.com/repos/acme/demo/commits/deadbeef":
                return httpx.Response(404)
            if url == f"https://api.github.com/repos/acme/demo/git/trees/{head_tree}?recursive=1":
                return httpx.Response(
                    200,
                    json={
                        "sha": head_tree,
                        "truncated": False,
                        "tree": [
                            {"path": "app/main.py", "type": "blob", "size": len(head_main), "sha": compute_git_blob_sha(head_main)},
                            {"path": "app/util.py", "type": "blob", "size": len(head_util), "sha": compute_git_blob_sha(head_util)},
                        ],
                    },
                )
            if url == f"https://api.github.com/repos/acme/demo/git/trees/{old_tree}?recursive=1":
                return httpx.Response(
                    200,
                    json={
                        "sha": old_tree,
                        "truncated": False,
                        "tree": [
                            {"path": "app/main.py", "type": "blob", "size": len(old_main), "sha": compute_git_blob_sha(old_main)},
                            {"path": "app/util.py", "type": "blob", "size": len(old_util), "sha": compute_git_blob_sha(old_util)},
                        ],
                    },
                )
            if url.endswith(f"/{head_sha}/app/main.py"):
                return httpx.Response(200, content=head_main)
            if url.endswith(f"/{head_sha}/app/util.py"):
                return httpx.Response(200, content=head_util)
            if url.endswith(f"/{old_sha}/app/main.py"):
                return httpx.Response(200, content=old_main)
            if url.endswith(f"/{old_sha}/app/util.py"):
                return httpx.Response(200, content=old_util)
            return httpx.Response(404)

        mock_gh = GitHubService(settings=Settings(_env_file=None), transport=httpx.MockTransport(handler))
        transport = httpx.ASGITransport(app=fastapi_app)
        with (
            mock.patch.object(repository_route, "github_service", mock_gh),
            mock.patch.object(query_route, "chunk_store", self.store),
            mock.patch.object(query_route, "retrieval_service", self.retrieval),
            mock.patch.object(query_route, "answer_service", self.answer_svc),
        ):
            async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
                # 1. Index HEAD (no commit_sha)
                r1 = await client.post("/api/repository/index", json={"url": "https://github.com/acme/demo"})
                self.assertEqual(r1.status_code, 200)
                self.assertEqual(r1.json()["commit_sha"], head_sha)
                self.assertFalse(r1.json()["replaced_existing"])

                # 2. Index older commit by short SHA -> resolved to full 40-char SHA, preserves HEAD
                r2 = await client.post(
                    "/api/repository/index",
                    json={"url": "https://github.com/acme/demo", "commit_sha": old_short},
                )
                self.assertEqual(r2.status_code, 200)
                self.assertEqual(r2.json()["commit_sha"], old_sha)
                self.assertFalse(r2.json()["replaced_existing"])

                # 3. Re-index same older commit -> idempotent
                r3 = await client.post(
                    "/api/repository/index",
                    json={"url": "https://github.com/acme/demo", "commit_sha": old_short},
                )
                self.assertEqual(r3.status_code, 200)
                self.assertTrue(r3.json()["replaced_existing"])

                # 4. Invalid commit SHA -> 400; missing commit SHA -> 404
                fastapi_app.state.rate_limiter.reset()
                bad_sha = await client.post(
                    "/api/repository/index",
                    json={"url": "https://github.com/acme/demo", "commit_sha": "not-hex!"},
                )
                self.assertEqual(bad_sha.status_code, 400)

                missing_sha = await client.post(
                    "/api/repository/index",
                    json={"url": "https://github.com/acme/demo", "commit_sha": "deadbeef"},
                )
                self.assertEqual(missing_sha.status_code, 404)

                # 5. Snapshots list has both distinct commits
                snaps = await client.get("/api/repository/snapshots", params={"repository": "acme/demo"})
                self.assertEqual(snaps.status_code, 200)
                self.assertEqual({s["commit_sha"] for s in snaps.json()["snapshots"]}, {head_sha, old_sha})

                # 6. Compare older commit -> HEAD shows modified app/util.py and impacted app/main.py
                cmp_resp = await client.post(
                    "/api/repository/compare",
                    json={
                        "repository": "acme/demo",
                        "base_commit_sha": old_sha,
                        "target_commit_sha": head_sha,
                    },
                )
                self.assertEqual(cmp_resp.status_code, 200)
                cmp_data = cmp_resp.json()
                self.assertEqual([f["file_path"] for f in cmp_data["modified_files"]], ["app/util.py"])
                self.assertEqual(cmp_data["unchanged_files"], 1)
                self.assertEqual(cmp_data["impacted_files"][0]["file_path"], "app/main.py")


if __name__ == "__main__":
    unittest.main()
