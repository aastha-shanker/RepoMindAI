import os
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest import mock

import httpx
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes import query as query_route
from app.api.routes import repository as repository_route
from app.core.config import Settings
from app.core.rate_limit import (
    RateLimitMiddleware,
    SlidingWindowRateLimiter,
    resolve_client_ip,
)
from app.main import app as main_app
from app.models.code_chunk import CodeChunk
from app.repositories.chunk_store import ChunkStore
from app.services.github_service import GitHubService, compute_git_blob_sha
from app.services.retrieval_service import RetrievalService


class _FakeClock:
    def __init__(self, start: float = 100.0):
        self.now = start

    def __call__(self) -> float:
        return self.now


class _StubEmbedder:
    model_name = "mock-embed"

    async def embed_texts(self, texts: list[str]) -> list[list[float]]:
        return [[0.1, 0.2, 0.3] for _ in texts]


class TestRateLimiting(unittest.IsolatedAsyncioTestCase):
    def test_sliding_window_independent_routes_and_ips(self):
        clock = _FakeClock()
        limiter = SlidingWindowRateLimiter(window_seconds=60, clock=clock)

        self.assertEqual(limiter.check(client_ip="1.1.1.1", route_key="/a", limit=2), (True, 0))
        self.assertEqual(limiter.check(client_ip="1.1.1.1", route_key="/a", limit=2), (True, 0))
        allowed, retry_after = limiter.check(client_ip="1.1.1.1", route_key="/a", limit=2)
        self.assertFalse(allowed)
        self.assertGreaterEqual(retry_after, 1)

        # Different route and different IP remain unaffected
        self.assertTrue(limiter.check(client_ip="1.1.1.1", route_key="/b", limit=2)[0])
        self.assertTrue(limiter.check(client_ip="2.2.2.2", route_key="/a", limit=2)[0])

        # Window expiration restores capacity
        clock.now += 61.0
        self.assertTrue(limiter.check(client_ip="1.1.1.1", route_key="/a", limit=2)[0])

    async def test_middleware_returns_429_and_blocks_spoofed_forwarded_for(self):
        settings = Settings(
            _env_file=None,
            rate_limit_enabled=True,
            rate_limit_window_seconds=60,
            rate_limit_search_per_minute=2,
            trust_proxy_headers=False,
        )
        test_app = FastAPI()
        test_app.add_middleware(RateLimitMiddleware, settings=settings)

        @test_app.post("/api/query/search")
        async def _search():
            return {"ok": True}

        @test_app.get("/health")
        async def _health():
            return {"status": "ok"}

        transport = httpx.ASGITransport(app=test_app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            # Spoofed X-Forwarded-For must be ignored when trust_proxy_headers=False
            r1 = await client.post("/api/query/search", headers={"X-Forwarded-For": "9.9.9.1"})
            r2 = await client.post("/api/query/search", headers={"X-Forwarded-For": "9.9.9.2"})
            r3 = await client.post("/api/query/search", headers={"X-Forwarded-For": "9.9.9.3"})
            self.assertEqual(r1.status_code, 200)
            self.assertEqual(r2.status_code, 200)
            self.assertEqual(r3.status_code, 429)
            self.assertIsNotNone(r3.headers.get("retry-after"))

            # Health GET endpoint is never rate-limited
            h = await client.get("/health")
            self.assertEqual(h.status_code, 200)

    def test_trusted_proxy_uses_forwarded_for(self):
        from starlette.requests import Request

        scope = {
            "type": "http",
            "method": "POST",
            "path": "/api/query/search",
            "headers": [(b"x-forwarded-for", b"203.0.113.10, 10.0.0.1")],
            "client": ("127.0.0.1", 55555),
        }
        req = Request(scope)

        untrusted_cfg = Settings(_env_file=None, trust_proxy_headers=False)
        self.assertEqual(resolve_client_ip(req, untrusted_cfg), "127.0.0.1")

        trusted_cfg = Settings(
            _env_file=None,
            trust_proxy_headers=True,
            trusted_proxy_ips=["127.0.0.1"],
        )
        self.assertEqual(resolve_client_ip(req, trusted_cfg), "203.0.113.10")

        wrong_proxy_cfg = Settings(
            _env_file=None,
            trust_proxy_headers=True,
            trusted_proxy_ips=["10.0.0.2"],
        )
        self.assertEqual(resolve_client_ip(req, wrong_proxy_cfg), "127.0.0.1")


class TestSQLiteReliabilityAndStorageCap(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        main_app.state.rate_limiter.reset()
        self._tmpdir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self._tmpdir.name, "wal_test.db")
        self.store = ChunkStore(db_path=self.db_path, busy_timeout_ms=5000)

    def tearDown(self):
        self._tmpdir.cleanup()

    def _chunk(self, repo: str, commit_sha: str, idx: int) -> CodeChunk:
        return CodeChunk(
            chunk_id=f"{repo}:{commit_sha}:{idx}",
            repository=repo,
            commit_sha=commit_sha,
            file_path="app.py",
            file_sha="f" * 40,
            language="python",
            file_type="source_code",
            chunk_type="generic",
            start_line=1,
            end_line=2,
            content=f"x = {idx}\n",
        )

    def test_wal_mode_and_busy_timeout_applied(self):
        with self.store._connect() as conn:
            mode = conn.execute("PRAGMA journal_mode").fetchone()[0]
            busy = conn.execute("PRAGMA busy_timeout").fetchone()[0]
        self.assertEqual(str(mode).lower(), "wal")
        self.assertEqual(int(busy), 5000)

    def test_concurrent_reads_and_writes(self):
        def writer(i: int) -> int:
            sha = f"{i:040x}"
            cnt, _ = self.store.upsert_repository_chunks(
                repository="acme/conc",
                commit_sha=sha,
                tree_sha=sha,
                chunks=[self._chunk("acme/conc", sha, i)],
                embeddings=[[0.1, 0.2, 0.3]],
                embedding_model="mock",
            )
            return cnt

        def reader(_: int) -> int:
            return self.store.count_snapshots()

        with ThreadPoolExecutor(max_workers=4) as pool:
            write_futs = [pool.submit(writer, i) for i in range(6)]
            read_futs = [pool.submit(reader, i) for i in range(6)]
            self.assertEqual(sum(f.result() for f in write_futs), 6)
            for f in read_futs:
                self.assertGreaterEqual(f.result(), 0)
        self.assertEqual(self.store.count_snapshots(), 6)

    async def test_storage_cap_rejects_new_snapshot_but_allows_reindex(self):
        sha1 = "1" * 40
        sha2 = "2" * 40
        tree1 = "a" * 40
        tree2 = "b" * 40
        content = b"def ok():\n    return 1\n"
        blob_sha = compute_git_blob_sha(content)

        def make_gh(commit_sha: str, tree_sha: str) -> GitHubService:
            def handler(request: httpx.Request) -> httpx.Response:
                url = str(request.url)
                if url.endswith("/repos/acme/cap"):
                    return httpx.Response(
                        200,
                        json={
                            "full_name": "acme/cap",
                            "description": "Cap test",
                            "language": "Python",
                            "stargazers_count": 0,
                            "default_branch": "main",
                        },
                    )
                if url.endswith("/branches/main"):
                    return httpx.Response(
                        200,
                        json={"commit": {"sha": commit_sha, "commit": {"tree": {"sha": tree_sha}}}},
                    )
                if "/git/trees/" in url:
                    return httpx.Response(
                        200,
                        json={
                            "sha": tree_sha,
                            "truncated": False,
                            "tree": [{"path": "app.py", "type": "blob", "size": len(content), "sha": blob_sha}],
                        },
                    )
                return httpx.Response(200, content=content)

            return GitHubService(settings=Settings(_env_file=None), transport=httpx.MockTransport(handler))

        capped_settings = Settings(_env_file=None, max_indexed_snapshots=1, rate_limit_enabled=False)
        retrieval = RetrievalService(chunk_store=self.store, embedding_provider=_StubEmbedder())
        transport = httpx.ASGITransport(app=main_app)

        with (
            mock.patch.object(query_route, "get_settings", return_value=capped_settings),
            mock.patch.object(query_route, "chunk_store", self.store),
            mock.patch.object(query_route, "retrieval_service", retrieval),
            mock.patch.object(repository_route, "github_service", make_gh(sha1, tree1)),
        ):
            async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
                r1 = await client.post("/api/repository/index", json={"url": "https://github.com/acme/cap"})
                self.assertEqual(r1.status_code, 200)
                self.assertFalse(r1.json()["replaced_existing"])

                # Re-indexing the same existing snapshot is still allowed at capacity
                r_reindex = await client.post("/api/repository/index", json={"url": "https://github.com/acme/cap"})
                self.assertEqual(r_reindex.status_code, 200)
                self.assertTrue(r_reindex.json()["replaced_existing"])

        with (
            mock.patch.object(query_route, "get_settings", return_value=capped_settings),
            mock.patch.object(query_route, "chunk_store", self.store),
            mock.patch.object(query_route, "retrieval_service", retrieval),
            mock.patch.object(repository_route, "github_service", make_gh(sha2, tree2)),
        ):
            async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
                r2 = await client.post("/api/repository/index", json={"url": "https://github.com/acme/cap"})
                self.assertEqual(r2.status_code, 507)
                self.assertIn("Snapshot storage limit reached", r2.json()["detail"])
                self.assertEqual(self.store.count_snapshots(), 1)

    async def test_manual_delete_cascades_and_preserves_other_snapshots(self):
        from app.models.code_intelligence import FileDependency, SourceLocation, SymbolReference

        sha1 = "1" * 40
        sha2 = "2" * 40
        loc = SourceLocation(start_line=1, end_line=1)

        for sha in (sha1, sha2):
            self.store.upsert_repository_chunks(
                repository="acme/del",
                commit_sha=sha,
                tree_sha=sha,
                chunks=[self._chunk("acme/del", sha, 1)],
                embeddings=[[0.1, 0.2, 0.3]],
                embedding_model="mock",
                dependencies=[
                    FileDependency(
                        source_path="a.py",
                        import_source="import b",
                        module="b",
                        resolved_path="b.py",
                        classification="internal",
                        items=[],
                        location=loc,
                    )
                ],
                references=[
                    SymbolReference(
                        name="helper",
                        file_path="a.py",
                        location=loc,
                        kind="call",
                    )
                ],
            )

        transport = httpx.ASGITransport(app=main_app)
        with mock.patch.object(query_route, "chunk_store", self.store):
            async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
                del_resp = await client.delete(
                    "/api/repository/snapshot",
                    params={"repository": "acme/del", "commit_sha": sha1},
                )
                self.assertEqual(del_resp.status_code, 200)
                body = del_resp.json()
                self.assertEqual(body["chunks_deleted"], 1)
                self.assertEqual(body["dependencies_deleted"], 1)
                self.assertEqual(body["references_deleted"], 1)

                # Deleting missing snapshot returns 404
                miss_resp = await client.delete(
                    "/api/repository/snapshot",
                    params={"repository": "acme/del", "commit_sha": sha1},
                )
                self.assertEqual(miss_resp.status_code, 404)

        # sha1 fully removed with zero orphans; sha2 untouched
        self.assertFalse(self.store.snapshot_exists("acme/del", sha1))
        self.assertTrue(self.store.snapshot_exists("acme/del", sha2))
        self.assertEqual(self.store.count_snapshots(), 1)
        self.assertEqual(len(self.store.get_dependencies("acme/del", sha1)), 0)
        self.assertEqual(len(self.store.get_dependencies("acme/del", sha2)), 1)

        with self.store._connect() as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM symbol_references WHERE commit_sha = ?", (sha1,)).fetchone()[0], 0)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM symbol_references WHERE commit_sha = ?", (sha2,)).fetchone()[0], 1)

        # Re-indexing deleted snapshot works cleanly (replaced_existing=False)
        _, replaced = self.store.upsert_repository_chunks(
            repository="acme/del",
            commit_sha=sha1,
            tree_sha=sha1,
            chunks=[self._chunk("acme/del", sha1, 1)],
            embeddings=[[0.1, 0.2, 0.3]],
            embedding_model="mock",
        )
        self.assertFalse(replaced)
        self.assertEqual(self.store.count_snapshots(), 2)

    def test_cleanup_expired_snapshots_respects_retention_days(self):
        from datetime import datetime, timedelta, timezone

        old_sha = "a" * 40
        new_sha = "b" * 40
        for sha in (old_sha, new_sha):
            self.store.upsert_repository_chunks(
                repository="acme/ttl",
                commit_sha=sha,
                tree_sha=sha,
                chunks=[self._chunk("acme/ttl", sha, 1)],
                embeddings=[[0.1, 0.2, 0.3]],
                embedding_model="mock",
            )

        old_ts = (datetime.now(timezone.utc) - timedelta(days=10)).isoformat()
        with self.store._connect() as conn:
            conn.execute(
                "UPDATE indexed_repositories SET indexed_at = ? WHERE commit_sha = ?",
                (old_ts, old_sha),
            )

        # retention_days=0 disables expiry
        self.assertEqual(self.store.cleanup_expired_snapshots(0), 0)
        self.assertEqual(self.store.count_snapshots(), 2)

        # retention_days=7 removes only the 10-day-old snapshot
        removed = self.store.cleanup_expired_snapshots(7)
        self.assertEqual(removed, 1)
        self.assertFalse(self.store.snapshot_exists("acme/ttl", old_sha))
        self.assertTrue(self.store.snapshot_exists("acme/ttl", new_sha))


class TestProductionCORS(unittest.IsolatedAsyncioTestCase):
    async def test_configured_production_origin_allowed_and_unknown_rejected(self):
        prod_app = FastAPI()
        prod_app.add_middleware(
            CORSMiddleware,
            allow_origins=["https://repomind.example.com"],
            allow_credentials=False,
            allow_methods=["GET", "POST", "OPTIONS"],
            allow_headers=["Content-Type", "Accept"],
        )

        @prod_app.get("/health")
        async def _health():
            return {"ok": True}

        transport = httpx.ASGITransport(app=prod_app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            ok = await client.options(
                "/health",
                headers={
                    "Origin": "https://repomind.example.com",
                    "Access-Control-Request-Method": "GET",
                },
            )
            self.assertEqual(ok.headers.get("access-control-allow-origin"), "https://repomind.example.com")

            blocked = await client.options(
                "/health",
                headers={
                    "Origin": "https://untrusted.example.org",
                    "Access-Control-Request-Method": "GET",
                },
            )
            self.assertIsNone(blocked.headers.get("access-control-allow-origin"))


if __name__ == "__main__":
    unittest.main()
