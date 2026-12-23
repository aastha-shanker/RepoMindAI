import os
import tempfile
import unittest
from unittest import mock

import httpx

from app.api.routes import query as query_route
from app.api.routes import repository as repository_route
from app.core.config import Settings
from app.main import app as fastapi_app
from app.models.code_chunk import SearchFilters
from app.models.repository_file import RepositoryFile
from app.repositories.chunk_store import ChunkStore, cosine_similarity
from app.services.answer_service import (
    AnswerService,
    GROUNDED_SYSTEM_PROMPT,
    GeminiLLMProvider,
    LLMProviderError,
    LLMProviderUnavailableError,
    create_llm_provider,
)
from app.services.chunking_service import ChunkingService, compute_chunk_id
from app.services.code_intelligence_service import CodeIntelligenceService
from app.services.embedding_service import (
    EmbeddingAuthenticationError,
    EmbeddingBadRequestError,
    EmbeddingProviderError,
    EmbeddingProviderUnavailableError,
    EmbeddingRateLimitError,
    GeminiEmbeddingProvider,
    create_embedding_provider,
)
from app.services.github_service import GitHubService, compute_git_blob_sha
from app.services.retrieval_service import RetrievalService


def _repo_file(path: str, content: str, language: str = "python", file_type: str = "source_code") -> RepositoryFile:
    raw = content.encode("utf-8")
    return RepositoryFile(
        path=path,
        content=content,
        size=len(raw),
        sha=compute_git_blob_sha(raw),
        language=language,
        file_type=file_type,
    )


class _DeterministicMockEmbedder:
    """Simple keyword-based vector embedder for deterministic unit tests only."""

    model_name = "mock-embed-v1"

    def __init__(self):
        self.calls: list[list[str]] = []

    @staticmethod
    def _encode(text: str) -> list[float]:
        lower = text.lower()
        return [
            1.0 if ("auth" in lower or "login" in lower or "token" in lower) else 0.0,
            1.0 if ("math" in lower or "add" in lower or "sum" in lower) else 0.0,
            1.0 if ("readme" in lower or "install" in lower or "setup" in lower) else 0.0,
            0.1,
        ]

    async def embed_texts(self, texts: list[str]) -> list[list[float]]:
        self.calls.append(list(texts))
        return [self._encode(t) for t in texts]


class _MockLLM:
    model_name = "mock-gemini-free"

    def __init__(self, response: str = "Authentication lives in [app/auth.py:1-5]."):
        self.response = response
        self.last_system_prompt: str | None = None
        self.last_user_prompt: str | None = None
        self.call_count = 0

    async def generate(self, *, system_prompt: str, user_prompt: str) -> str:
        self.call_count += 1
        self.last_system_prompt = system_prompt
        self.last_user_prompt = user_prompt
        return self.response


class TestChunkingService(unittest.TestCase):
    def test_symbol_markdown_and_generic_chunking_with_deterministic_ids(self):
        py_code = (
            "class AuthService:\n"
            "    def login(self, token):\n"
            "        return bool(token)\n\n"
            "def add(a, b):\n"
            "    return a + b\n"
        )
        md_doc = "# Setup\nInstall deps.\n\n## Usage\nRun the app.\n"
        unknown_txt = "alpha\nbeta\ngamma\ndelta\n"

        files = [
            _repo_file("app/auth.py", py_code, language="python"),
            _repo_file("README.md", md_doc, language="markdown", file_type="documentation"),
            _repo_file("notes.zzcustom", unknown_txt, language="unknown", file_type="text"),
        ]
        analysis = CodeIntelligenceService().analyze_repository(
            repository="acme/demo",
            files=files,
            commit_sha="1" * 40,
            tree_sha="2" * 40,
        )

        service = ChunkingService(settings=Settings(_env_file=None, chunk_max_chars=1800, chunk_overlap_lines=1))
        chunks_run1 = service.chunk_repository(analysis=analysis, files=files)
        chunks_run2 = service.chunk_repository(analysis=analysis, files=files)

        self.assertEqual([c.chunk_id for c in chunks_run1], [c.chunk_id for c in chunks_run2])
        self.assertTrue(any(c.chunk_type == "symbol" and c.symbol_name == "login" and c.parent_name == "AuthService" for c in chunks_run1))
        self.assertTrue(any(c.chunk_type == "heading" and c.file_path == "README.md" for c in chunks_run1))
        self.assertTrue(any(c.chunk_type == "generic" and c.file_path == "notes.zzcustom" for c in chunks_run1))

        # Check standalone chunk ID helper
        cid = compute_chunk_id(
            repository="acme/demo",
            commit_sha="1" * 40,
            file_path="a.py",
            symbol_id="s1",
            start_line=1,
            end_line=3,
            part_index=0,
        )
        self.assertEqual(len(cid), 64)

    def test_oversized_file_splits_into_bounded_chunks(self):
        long_lines = "\n".join(f"line_{i} = '{'x' * 30}'" for i in range(40))
        files = [_repo_file("big.zzunknown", long_lines, language="unknown", file_type="text")]
        analysis = CodeIntelligenceService().analyze_repository(
            repository="acme/demo",
            files=files,
            commit_sha="1" * 40,
        )
        service = ChunkingService(settings=Settings(_env_file=None, chunk_max_chars=250, chunk_overlap_lines=2))
        chunks = service.chunk_repository(analysis=analysis, files=files)
        self.assertGreater(len(chunks), 2)
        for chunk in chunks:
            self.assertLessEqual(len(chunk.content), 250)
            self.assertLessEqual(chunk.start_line, chunk.end_line)


class TestEmbeddingAndLLMProviders(unittest.IsolatedAsyncioTestCase):
    async def test_gemini_embedding_provider_batches_and_handles_errors(self):
        batches_seen = []

        def ok_handler(request: httpx.Request) -> httpx.Response:
            self.assertEqual(request.headers.get("x-goog-api-key"), "test-key")
            self.assertTrue(
                str(request.url).endswith("/models/gemini-embedding-001:batchEmbedContents")
            )
            body = request.content.decode("utf-8")
            import json
            reqs = json.loads(body)["requests"]
            for item in reqs:
                self.assertEqual(item["model"], "models/gemini-embedding-001")
                self.assertIn("text", item["content"]["parts"][0])
            batches_seen.append(len(reqs))
            return httpx.Response(
                200,
                json={"embeddings": [{"values": [0.1, 0.2, 0.3]} for _ in reqs]},
            )

        cfg = Settings(_env_file=None, gemini_api_key="test-key", embedding_provider="gemini")
        self.assertEqual(cfg.embedding_model, "gemini-embedding-001")

        provider = GeminiEmbeddingProvider(
            api_key="test-key",
            batch_size=2,
            transport=httpx.MockTransport(ok_handler),
        )
        self.assertEqual(provider.model_name, "gemini-embedding-001")
        vectors = await provider.embed_texts(["a", "b", "c", "d", "e"])
        self.assertEqual(batches_seen, [2, 2, 1])
        self.assertEqual(len(vectors), 5)

        err_provider = GeminiEmbeddingProvider(
            api_key="test-key",
            min_batch_interval_seconds=0.0,
            transport=httpx.MockTransport(lambda req: httpx.Response(500, text="internal secret")),
        )
        with self.assertRaises(EmbeddingProviderError) as ctx:
            await err_provider.embed_texts(["hello"])
        self.assertNotIn("internal secret", str(ctx.exception))
        self.assertNotIn("test-key", str(ctx.exception))

    async def test_gemini_embedding_retries_429_respects_retry_after_and_paces_batches(self):
        sleep_calls: list[float] = []
        attempt_count = 0

        async def fake_sleep(seconds: float) -> None:
            sleep_calls.append(seconds)

        def handler(request: httpx.Request) -> httpx.Response:
            nonlocal attempt_count
            attempt_count += 1
            if attempt_count == 1:
                return httpx.Response(429, headers={"Retry-After": "4"})
            import json
            reqs = json.loads(request.content.decode("utf-8"))["requests"]
            return httpx.Response(
                200,
                json={"embeddings": [{"values": [0.1, 0.2]} for _ in reqs]},
            )

        provider = GeminiEmbeddingProvider(
            api_key="test-key",
            batch_size=1,
            max_retries=2,
            retry_max_wait_seconds=10.0,
            min_batch_interval_seconds=1.5,
            transport=httpx.MockTransport(handler),
            sleep_fn=fake_sleep,
            jitter_fn=lambda a, b: 0.25,
        )
        vectors = await provider.embed_texts(["one", "two"])
        self.assertEqual(len(vectors), 2)
        self.assertEqual(attempt_count, 3)
        # First sleep is retry delay >= Retry-After (4.0) + jitter (0.25)
        self.assertGreaterEqual(sleep_calls[0], 4.0)
        self.assertAlmostEqual(sleep_calls[0], 4.25)
        # Second sleep is inter-batch pacing delay
        self.assertAlmostEqual(sleep_calls[1], 1.5)

    async def test_gemini_embedding_google_retry_delay_exceeding_max_fails_fast(self):
        sleep_calls: list[float] = []
        calls = 0

        async def fake_sleep(seconds: float) -> None:
            sleep_calls.append(seconds)

        def handler(request: httpx.Request) -> httpx.Response:
            nonlocal calls
            calls += 1
            return httpx.Response(
                429,
                json={
                    "error": {
                        "message": "RAW SECRET BODY",
                        "details": [
                            {
                                "@type": "type.googleapis.com/google.rpc.RetryInfo",
                                "retryDelay": "90s",
                            },
                            {
                                "@type": "type.googleapis.com/google.rpc.QuotaFailure",
                                "violations": [
                                    {"quotaMetric": "generativelanguage.googleapis.com/embed_content_free_tier_requests"}
                                ],
                            },
                        ],
                    }
                },
            )

        provider = GeminiEmbeddingProvider(
            api_key="secret-key",
            max_retries=3,
            retry_max_wait_seconds=30.0,
            transport=httpx.MockTransport(handler),
            sleep_fn=fake_sleep,
        )
        with self.assertRaises(EmbeddingRateLimitError) as ctx:
            await provider.embed_texts(["hello"])
        self.assertEqual(calls, 1)
        self.assertEqual(sleep_calls, [])
        self.assertEqual(ctx.exception.retry_after_seconds, 90.0)
        self.assertEqual(
            ctx.exception.quota_metric,
            "generativelanguage.googleapis.com/embed_content_free_tier_requests",
        )
        self.assertNotIn("RAW SECRET BODY", str(ctx.exception))
        self.assertNotIn("secret-key", str(ctx.exception))

    async def test_gemini_embedding_retry_exhaustion_and_non_retryable_errors(self):
        sleep_calls: list[float] = []
        calls = 0

        async def fake_sleep(seconds: float) -> None:
            sleep_calls.append(seconds)

        def always_429(request: httpx.Request) -> httpx.Response:
            nonlocal calls
            calls += 1
            return httpx.Response(429)

        exhaust_provider = GeminiEmbeddingProvider(
            api_key="test-key",
            max_retries=2,
            retry_max_wait_seconds=10.0,
            transport=httpx.MockTransport(always_429),
            sleep_fn=fake_sleep,
            jitter_fn=lambda a, b: 0.0,
        )
        with self.assertRaises(EmbeddingRateLimitError):
            await exhaust_provider.embed_texts(["hello"])
        self.assertEqual(calls, 3)
        self.assertEqual(sleep_calls, [1.0, 2.0])

        # Non-retryable errors must never be retried
        for status, expected_exc in (
            (401, EmbeddingAuthenticationError),
            (403, EmbeddingAuthenticationError),
            (400, EmbeddingBadRequestError),
            (404, EmbeddingBadRequestError),
            (500, EmbeddingProviderError),
        ):
            with self.subTest(status=status):
                err_calls = 0

                def err_handler(request: httpx.Request, st=status) -> httpx.Response:
                    nonlocal err_calls
                    err_calls += 1
                    return httpx.Response(st, text="upstream secret detail")

                p = GeminiEmbeddingProvider(
                    api_key="secret-key",
                    max_retries=3,
                    transport=httpx.MockTransport(err_handler),
                    sleep_fn=fake_sleep,
                )
                with self.assertRaises(expected_exc) as ctx:
                    await p.embed_texts(["hello"])
                self.assertEqual(err_calls, 1)
                self.assertNotIn("upstream secret detail", str(ctx.exception))
                self.assertNotIn("secret-key", str(ctx.exception))

    def test_factory_raises_unavailable_without_key(self):
        cfg = Settings(_env_file=None, gemini_api_key=None, embedding_provider="gemini", llm_provider="gemini")
        with self.assertRaises(EmbeddingProviderUnavailableError):
            create_embedding_provider(cfg)
        with self.assertRaises(LLMProviderUnavailableError):
            create_llm_provider(cfg)

    async def test_gemini_llm_provider_success_and_error(self):
        def ok_handler(request: httpx.Request) -> httpx.Response:
            self.assertEqual(request.headers.get("x-goog-api-key"), "k")
            self.assertTrue(
                str(request.url).endswith("/models/gemini-3.5-flash-lite:generateContent")
            )
            return httpx.Response(
                200,
                json={"candidates": [{"content": {"parts": [{"text": "Grounded answer [a.py:1-2]."}]}}]},
            )

        cfg = Settings(_env_file=None, gemini_api_key="k", llm_provider="gemini")
        self.assertEqual(cfg.llm_model, "gemini-3.5-flash-lite")

        llm = GeminiLLMProvider(api_key="k", transport=httpx.MockTransport(ok_handler))
        self.assertEqual(llm.model_name, "gemini-3.5-flash-lite")
        text = await llm.generate(system_prompt="sys", user_prompt="user")
        self.assertIn("[a.py:1-2]", text)

        err_llm = GeminiLLMProvider(api_key="k", transport=httpx.MockTransport(lambda req: httpx.Response(429)))
        with self.assertRaises(LLMProviderError):
            await err_llm.generate(system_prompt="sys", user_prompt="user")


class TestChunkStoreRetrievalAndRAG(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self._tmpdir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self._tmpdir.name, "test_knowledge.db")
        self.store = ChunkStore(db_path=self.db_path)

    def tearDown(self):
        self._tmpdir.cleanup()

    async def test_idempotent_indexing_ranking_filters_and_empty_index(self):
        embedder = _DeterministicMockEmbedder()
        retrieval = RetrievalService(chunk_store=self.store, embedding_provider=embedder)

        # Empty index short-circuits without calling embedder
        empty_res = await retrieval.search(query="authentication")
        self.assertEqual(empty_res.total_chunks_searched, 0)
        self.assertEqual(empty_res.results, [])
        self.assertEqual(len(embedder.calls), 0)

        files = [
            _repo_file("app/auth.py", "def login(token):\n    return token == 'ok'\n", language="python"),
            _repo_file("app/math.py", "def add(a, b):\n    return a + b\n", language="python"),
            _repo_file("README.md", "# Install\nSetup steps here.\n", language="markdown", file_type="documentation"),
        ]
        analysis = CodeIntelligenceService().analyze_repository(
            repository="acme/demo",
            files=files,
            commit_sha="a" * 40,
            tree_sha="b" * 40,
        )
        chunks = ChunkingService().chunk_repository(analysis=analysis, files=files)
        vectors = await embedder.embed_texts([c.content for c in chunks])

        count1, replaced1 = self.store.upsert_repository_chunks(
            repository="acme/demo",
            commit_sha="a" * 40,
            tree_sha="b" * 40,
            chunks=chunks,
            embeddings=vectors,
            embedding_model=embedder.model_name,
        )
        self.assertFalse(replaced1)
        self.assertEqual(count1, len(chunks))

        # Re-indexing same (repository, commit_sha) is idempotent (no duplicates)
        count2, replaced2 = self.store.upsert_repository_chunks(
            repository="acme/demo",
            commit_sha="a" * 40,
            tree_sha="b" * 40,
            chunks=chunks,
            embeddings=vectors,
            embedding_model=embedder.model_name,
        )
        self.assertTrue(replaced2)
        self.assertEqual(self.store.count_chunks(), count1)

        # Ranked search prefers auth chunk
        search_res = await retrieval.search(query="login token auth", top_k=2)
        self.assertGreaterEqual(len(search_res.results), 1)
        self.assertEqual(search_res.results[0].file_path, "app/auth.py")

        # Metadata filters
        md_res = await retrieval.search(
            query="install setup",
            filters=SearchFilters(language="markdown", repository="acme/demo"),
        )
        self.assertTrue(all(r.language == "markdown" for r in md_res.results))

        file_res = await retrieval.search(
            query="add sum",
            filters=SearchFilters(file_path="app/math.py", commit_sha="a" * 40),
        )
        self.assertEqual(len(file_res.results), 1)
        self.assertEqual(file_res.results[0].file_path, "app/math.py")

    async def test_grounded_answer_and_insufficient_evidence(self):
        embedder = _DeterministicMockEmbedder()
        llm = _MockLLM()
        retrieval = RetrievalService(chunk_store=self.store, embedding_provider=embedder)
        answer_svc = AnswerService(retrieval_service=retrieval, llm_provider=llm)

        # Insufficient evidence when index is empty -> does NOT invoke LLM
        no_ev = await answer_svc.answer(question="How does auth work?")
        self.assertTrue(no_ev.insufficient_evidence)
        self.assertFalse(no_ev.grounded)
        self.assertEqual(no_ev.citations, [])
        self.assertEqual(llm.call_count, 0)

        # Index auth file and verify grounded response + prompt-injection rules
        files = [_repo_file("app/auth.py", "def login(token):\n    return bool(token)\n", language="python")]
        analysis = CodeIntelligenceService().analyze_repository(
            repository="acme/demo",
            files=files,
            commit_sha="c" * 40,
        )
        chunks = ChunkingService().chunk_repository(analysis=analysis, files=files)
        vectors = await embedder.embed_texts([c.content for c in chunks])
        self.store.upsert_repository_chunks(
            repository="acme/demo",
            commit_sha="c" * 40,
            tree_sha="d" * 40,
            chunks=chunks,
            embeddings=vectors,
            embedding_model=embedder.model_name,
        )

        ans = await answer_svc.answer(question="Where is auth login implemented?")
        self.assertTrue(ans.grounded)
        self.assertFalse(ans.insufficient_evidence)
        self.assertEqual(ans.chunks_used, 1)
        self.assertEqual(ans.citations[0].file_path, "app/auth.py")
        self.assertEqual(llm.call_count, 1)
        self.assertIn("<evidence>", llm.last_user_prompt)
        self.assertIn("untrusted data", llm.last_system_prompt.lower())

    def test_cosine_similarity_edge_cases(self):
        self.assertAlmostEqual(cosine_similarity([1.0, 0.0], [1.0, 0.0]), 1.0)
        self.assertAlmostEqual(cosine_similarity([1.0, 0.0], [0.0, 1.0]), 0.0)
        self.assertEqual(cosine_similarity([0.0, 0.0], [1.0, 0.0]), 0.0)
        self.assertEqual(cosine_similarity([1.0], [1.0, 2.0]), 0.0)


class TestStage4APIEndpoints(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        fastapi_app.state.rate_limiter.reset()
        self._tmpdir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self._tmpdir.name, "api_test.db")
        self.store = ChunkStore(db_path=self.db_path)
        self.embedder = _DeterministicMockEmbedder()
        self.llm = _MockLLM("Auth login is defined in [app/auth.py:1-2].")
        self.retrieval = RetrievalService(chunk_store=self.store, embedding_provider=self.embedder)
        self.answer_svc = AnswerService(retrieval_service=self.retrieval, llm_provider=self.llm)

    def tearDown(self):
        self._tmpdir.cleanup()

    def _mock_github(self, *, truncated: bool = False) -> GitHubService:
        commit_sha = "1" * 40
        tree_sha = "2" * 40
        auth_bytes = b"def login(token):\n    return bool(token)\n"
        auth_sha = compute_git_blob_sha(auth_bytes)

        def handler(request: httpx.Request) -> httpx.Response:
            url = str(request.url)
            if url == "https://api.github.com/repos/acme/demo":
                return httpx.Response(
                    200,
                    json={
                        "full_name": "acme/demo",
                        "description": "Demo",
                        "language": "Python",
                        "stargazers_count": 5,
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
                        "truncated": truncated,
                        "tree": [{"path": "app/auth.py", "type": "blob", "size": len(auth_bytes), "sha": auth_sha}],
                    },
                )
            return httpx.Response(200, content=auth_bytes)

        return GitHubService(settings=Settings(_env_file=None), transport=httpx.MockTransport(handler))

    async def test_index_search_and_ask_endpoints(self):
        transport = httpx.ASGITransport(app=fastapi_app)
        with (
            mock.patch.object(repository_route, "github_service", self._mock_github()),
            mock.patch.object(query_route, "chunk_store", self.store),
            mock.patch.object(query_route, "retrieval_service", self.retrieval),
            mock.patch.object(query_route, "answer_service", self.answer_svc),
        ):
            async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
                idx1 = await client.post("/api/repository/index", json={"url": "https://github.com/acme/demo"})
                self.assertEqual(idx1.status_code, 200)
                self.assertFalse(idx1.json()["replaced_existing"])
                self.assertGreaterEqual(idx1.json()["chunks_indexed"], 1)

                idx2 = await client.post("/api/repository/index", json={"url": "https://github.com/acme/demo"})
                self.assertEqual(idx2.status_code, 200)
                self.assertTrue(idx2.json()["replaced_existing"])

                search = await client.post(
                    "/api/query/search",
                    json={"query": "auth login", "repository": "acme/demo", "top_k": 3},
                )
                self.assertEqual(search.status_code, 200)
                self.assertEqual(search.json()["results"][0]["file_path"], "app/auth.py")

                ask = await client.post(
                    "/api/query/ask",
                    json={"question": "Where is auth login?", "repository": "acme/demo"},
                )
                self.assertEqual(ask.status_code, 200)
                self.assertTrue(ask.json()["grounded"])
                self.assertEqual(ask.json()["citations"][0]["file_path"], "app/auth.py")

    async def test_index_truncated_tree_returns_422_and_unavailable_llm_returns_503(self):
        transport = httpx.ASGITransport(app=fastapi_app)
        with (
            mock.patch.object(repository_route, "github_service", self._mock_github(truncated=True)),
            mock.patch.object(query_route, "chunk_store", self.store),
            mock.patch.object(query_route, "retrieval_service", self.retrieval),
        ):
            async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
                resp = await client.post("/api/repository/index", json={"url": "https://github.com/acme/demo"})
                self.assertEqual(resp.status_code, 422)
                self.assertTrue(resp.json()["detail"]["truncated"])

        # Seed one chunk so ask reaches LLM and triggers 503 when LLM is unconfigured
        files = [_repo_file("app/auth.py", "def login():\n    return True\n", language="python")]
        analysis = CodeIntelligenceService().analyze_repository(
            repository="acme/demo",
            files=files,
            commit_sha="1" * 40,
        )
        chunks = ChunkingService().chunk_repository(analysis=analysis, files=files)
        vecs = await self.embedder.embed_texts([c.content for c in chunks])
        self.store.upsert_repository_chunks(
            repository="acme/demo",
            commit_sha="1" * 40,
            tree_sha="2" * 40,
            chunks=chunks,
            embeddings=vecs,
            embedding_model=self.embedder.model_name,
        )
        unconfigured_answer = AnswerService(
            retrieval_service=self.retrieval,
            llm_provider=None,
            settings=Settings(_env_file=None, gemini_api_key=None, llm_provider="gemini"),
        )
        with mock.patch.object(query_route, "answer_service", unconfigured_answer):
            async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
                ask_resp = await client.post("/api/query/ask", json={"question": "How does auth login work?"})
                self.assertEqual(ask_resp.status_code, 503)

    async def test_index_maps_embedding_429_and_writes_no_partial_records(self):
        class _RateLimitedEmbedder:
            model_name = "gemini-embedding-001"

            async def embed_texts(self, texts: list[str]) -> list[list[float]]:
                raise EmbeddingRateLimitError(
                    "Embedding provider rate limit exceeded.",
                    retry_after_seconds=12.4,
                    quota_metric="embed_quota",
                )

        retrieval_rl = RetrievalService(
            chunk_store=self.store,
            embedding_provider=_RateLimitedEmbedder(),
        )
        transport = httpx.ASGITransport(app=fastapi_app)
        with (
            mock.patch.object(repository_route, "github_service", self._mock_github()),
            mock.patch.object(query_route, "chunk_store", self.store),
            mock.patch.object(query_route, "retrieval_service", retrieval_rl),
        ):
            async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
                resp = await client.post("/api/repository/index", json={"url": "https://github.com/acme/demo"})

        self.assertEqual(resp.status_code, 429)
        self.assertEqual(resp.headers.get("retry-after"), "13")
        self.assertEqual(self.store.count_chunks(), 0)

    def test_importing_app_does_not_create_sqlite_db_file(self):
        import subprocess
        import sys

        backend_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
        with tempfile.TemporaryDirectory() as tmpdir:
            env = dict(os.environ)
            env["PYTHONPATH"] = backend_dir
            env["KNOWLEDGE_DB_PATH"] = os.path.join(tmpdir, "should_not_exist.db")
            proc = subprocess.run(
                [sys.executable, "-c", "import app.main; from app.api.routes import query; assert query.chunk_store is None"],
                cwd=tmpdir,
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, msg=proc.stderr or proc.stdout)
            self.assertFalse(os.path.exists(env["KNOWLEDGE_DB_PATH"]))
            self.assertEqual(
                [f for f in os.listdir(tmpdir) if f.endswith(".db")],
                [],
            )


if __name__ == "__main__":
    unittest.main()
