import unittest
from unittest import mock

import httpx

from app.api.routes import repository as repository_route
from app.core.config import Settings
from app.main import app as fastapi_app
from app.services.file_filter import FileFilter
from app.services.github_service import (
    GitHubConnectionError,
    GitHubForbiddenError,
    GitHubNotFoundError,
    GitHubRateLimitError,
    GitHubService,
    GitHubTimeoutError,
    GitHubUpstreamError,
    compute_git_blob_sha,
    parse_rate_limit_headers,
)


def _make_settings(**overrides) -> Settings:
    defaults = {
        "github_token": None,
        "github_user_agent": "RepoMind-AI-Test/0.1.0",
        "max_file_size_bytes": 500 * 1024,
        "max_total_size_bytes": 5 * 1024 * 1024,
        "max_files": 30,
        "max_concurrent_requests": 4,
        "max_skipped_samples": 50,
    }
    defaults.update(overrides)
    return Settings(_env_file=None, **defaults)


def _std_rate_headers(remaining: int = 58, limit: int = 60, reset_at: int = 1700000000) -> dict[str, str]:
    return {
        "X-RateLimit-Limit": str(limit),
        "X-RateLimit-Remaining": str(remaining),
        "X-RateLimit-Reset": str(reset_at),
    }


def _repo_metadata(owner: str = "acme", repo: str = "demo", branch: str = "main") -> dict:
    return {
        "full_name": f"{owner}/{repo}",
        "description": "Demo repository",
        "language": "Python",
        "stargazers_count": 7,
        "default_branch": branch,
    }


def _branch_payload(commit_sha: str, tree_sha: str) -> dict:
    return {
        "name": "main",
        "commit": {
            "sha": commit_sha,
            "commit": {
                "tree": {
                    "sha": tree_sha,
                }
            },
        },
    }


class TestFileFilter(unittest.TestCase):
    def setUp(self):
        self.file_filter = FileFilter()

    def test_excludes_directories_nested_and_case_insensitive(self):
        paths = [
            ".git/config",
            "frontend/node_modules/react/index.js",
            "backend/VENV/lib/site.py",
            "app/__pycache__/main.cpython-311.pyc",
            ".pytest_cache/README.md",
            "rust/target/debug/app",
            "web/.next/static/chunk.js",
            "infra/.terraform/providers/lock",
            "pkg.egg-info/PKG-INFO",
        ]
        for path in paths:
            with self.subTest(path=path):
                decision = self.file_filter.evaluate(path)
                self.assertTrue(decision.exclude)
                self.assertEqual(decision.reason, "excluded_directory")

    def test_excludes_sensitive_files_and_preserves_safe_env_templates(self):
        sensitive = [
            ".env",
            ".env.local",
            ".env.production",
            ".env.custom",
            "config/.npmrc",
            "id_rsa",
            "id_ed25519",
            "credentials.json",
            "secrets.yaml",
            "service-account.json",
        ]
        for path in sensitive:
            with self.subTest(path=path):
                decision = self.file_filter.evaluate(path)
                self.assertTrue(decision.exclude)
                self.assertEqual(decision.reason, "sensitive_file")

        safe_templates = [
            ".env.example",
            ".env.sample",
            ".env.template",
            "backend/.env.example",
        ]
        for path in safe_templates:
            with self.subTest(path=path):
                decision = self.file_filter.evaluate(path)
                self.assertFalse(decision.exclude)
                self.assertIsNone(decision.reason)

    def test_excludes_keys_databases_lockfiles_minified_and_binary_extensions(self):
        cases = [
            ("certs/server.pem", "private_key_or_cert"),
            ("certs/private.key", "private_key_or_cert"),
            ("data/app.sqlite3", "database_file"),
            ("data/local.db", "database_file"),
            ("package-lock.json", "lockfile"),
            ("uv.lock", "lockfile"),
            ("go.sum", "lockfile"),
            ("static/app.min.js", "generated_or_minified"),
            ("static/app.js.map", "generated_or_minified"),
            ("assets/logo.png", "binary_extension"),
            ("bin/tool.exe", "binary_extension"),
            ("lib/module.wasm", "binary_extension"),
        ]
        for path, expected_reason in cases:
            with self.subTest(path=path):
                decision = self.file_filter.evaluate(path)
                self.assertTrue(decision.exclude)
                self.assertEqual(decision.reason, expected_reason)

    def test_language_agnostic_allows_arbitrary_and_unknown_extensions(self):
        allowed = [
            "README.md",
            "src/main.py",
            "src/index.ts",
            "cmd/server.go",
            "src/lib.rs",
            "src/main.zig",
            "src/app.gleam",
            "notes/spec.mycustomext",
            "Makefile",
            "Dockerfile",
        ]
        for path in allowed:
            with self.subTest(path=path):
                decision = self.file_filter.evaluate(path)
                self.assertFalse(decision.exclude)


class TestRateLimitAndShaHelpers(unittest.TestCase):
    def test_compute_git_blob_sha_matches_known_git_hash(self):
        # Known Git blob SHA-1 for "hello\n"
        self.assertEqual(
            compute_git_blob_sha(b"hello\n"),
            "ce013625030ba8dba906f756967f9e9ca394464a",
        )

    def test_parse_rate_limit_headers(self):
        headers = httpx.Headers(
            {
                "X-RateLimit-Limit": "60",
                "X-RateLimit-Remaining": "0",
                "X-RateLimit-Reset": "1700001234",
                "Retry-After": "42",
            }
        )
        info = parse_rate_limit_headers(headers)
        self.assertIsNotNone(info)
        self.assertEqual(info.limit, 60)
        self.assertEqual(info.remaining, 0)
        self.assertEqual(info.reset_at, 1700001234)
        self.assertEqual(info.retry_after_seconds, 42)

    def test_parse_rate_limit_headers_ignores_invalid_values(self):
        headers = httpx.Headers({"Retry-After": "not-an-int"})
        self.assertIsNone(parse_rate_limit_headers(headers))


class TestGitHubServiceDeterministicIngestion(unittest.IsolatedAsyncioTestCase):
    async def test_commit_and_tree_sha_pinning_headers_and_shared_client(self):
        commit_sha = "1" * 40
        tree_sha = "2" * 40
        readme_bytes = b"# Demo\n"
        custom_bytes = b"hello unknown language\n"
        readme_sha = compute_git_blob_sha(readme_bytes)
        custom_sha = compute_git_blob_sha(custom_bytes)

        requests_seen: list[httpx.Request] = []

        def handler(request: httpx.Request) -> httpx.Response:
            requests_seen.append(request)
            url = str(request.url)

            if url == "https://api.github.com/repos/acme/demo":
                return httpx.Response(200, json=_repo_metadata(), headers=_std_rate_headers(59))

            if url == "https://api.github.com/repos/acme/demo/branches/main":
                return httpx.Response(
                    200,
                    json=_branch_payload(commit_sha, tree_sha),
                    headers=_std_rate_headers(58),
                )

            if url == f"https://api.github.com/repos/acme/demo/git/trees/{tree_sha}?recursive=1":
                return httpx.Response(
                    200,
                    json={
                        "sha": tree_sha,
                        "truncated": False,
                        "tree": [
                            {"path": "src", "type": "tree", "sha": "9" * 40},
                            {"path": "README.md", "type": "blob", "size": len(readme_bytes), "sha": readme_sha},
                            {"path": "notes.zzunknown", "type": "blob", "size": len(custom_bytes), "sha": custom_sha},
                        ],
                    },
                    headers=_std_rate_headers(57),
                )

            if url == f"https://raw.githubusercontent.com/acme/demo/{commit_sha}/README.md":
                return httpx.Response(200, content=readme_bytes)

            if url == f"https://raw.githubusercontent.com/acme/demo/{commit_sha}/notes.zzunknown":
                return httpx.Response(200, content=custom_bytes)

            return httpx.Response(404, json={"message": "Not Found"})

        service = GitHubService(
            settings=_make_settings(github_token="secret-token-value"),
            transport=httpx.MockTransport(handler),
        )

        # Verify shared client usage: create_client called exactly once
        real_create = service.create_client
        with mock.patch.object(service, "create_client", wraps=real_create) as create_spy:
            result = await service.ingest_repository("acme", "demo")
            self.assertEqual(create_spy.call_count, 1)

        self.assertEqual(result["commit_sha"], commit_sha)
        self.assertEqual(result["tree_sha"], tree_sha)
        self.assertFalse(result["truncated"])
        self.assertEqual(result["rate_limit"].remaining, 57)

        # API requests include Accept, User-Agent, Authorization
        api_requests = [r for r in requests_seen if r.url.host == "api.github.com"]
        self.assertEqual(len(api_requests), 3)
        for req in api_requests:
            self.assertEqual(req.headers.get("accept"), "application/vnd.github+json")
            self.assertEqual(req.headers.get("user-agent"), "RepoMind-AI-Test/0.1.0")
            self.assertEqual(req.headers.get("authorization"), "Bearer secret-token-value")

        # Raw requests are pinned to commit_sha and do NOT send Authorization header
        raw_requests = [r for r in requests_seen if r.url.host == "raw.githubusercontent.com"]
        self.assertEqual(len(raw_requests), 2)
        for req in raw_requests:
            self.assertIn(f"/{commit_sha}/", req.url.path)
            self.assertIsNone(req.headers.get("authorization"))

        # Unknown extension was collected with unknown language / text classification
        collected_by_path = {f.path: f for f in result["collection"]["files"]}
        self.assertIn("README.md", collected_by_path)
        self.assertIn("notes.zzunknown", collected_by_path)
        self.assertEqual(collected_by_path["notes.zzunknown"].language, "unknown")
        self.assertEqual(collected_by_path["notes.zzunknown"].file_type, "text")
        self.assertEqual(collected_by_path["notes.zzunknown"].sha, custom_sha)

    async def test_diagnostics_and_rejection_reasons_are_consistent(self):
        commit_sha = "a" * 40
        valid_bytes = b"print('ok')\n"
        valid_sha = compute_git_blob_sha(valid_bytes)
        tampered_expected_sha = "f" * 40
        binary_bytes = b"abc\x00def"
        binary_sha = compute_git_blob_sha(binary_bytes)
        invalid_utf8_bytes = b"\xff\xfe\xfd"
        invalid_utf8_sha = compute_git_blob_sha(invalid_utf8_bytes)
        deferred_bytes = b"deferred = True\n"
        deferred_sha = compute_git_blob_sha(deferred_bytes)

        tree = [
            {"path": "src", "type": "tree", "sha": "0" * 40},
            {"path": "node_modules/a/index.js", "type": "blob", "size": 20, "sha": "1" * 40},
            {"path": ".env", "type": "blob", "size": 10, "sha": "2" * 40},
            {"path": "empty.txt", "type": "blob", "size": 0, "sha": "3" * 40},
            {"path": "huge.txt", "type": "blob", "size": 2000, "sha": "4" * 40},
            {"path": "main.py", "type": "blob", "size": len(valid_bytes), "sha": valid_sha},
            {"path": "tampered.py", "type": "blob", "size": len(valid_bytes), "sha": tampered_expected_sha},
            {"path": "blob.dat", "type": "blob", "size": len(binary_bytes), "sha": binary_sha},
            {"path": "bad_utf8.txt", "type": "blob", "size": len(invalid_utf8_bytes), "sha": invalid_utf8_sha},
            {"path": "missing_raw.py", "type": "blob", "size": 10, "sha": "5" * 40},
            {"path": "timeout.py", "type": "blob", "size": 10, "sha": "6" * 40},
            {"path": "z_deferred.py", "type": "blob", "size": len(deferred_bytes), "sha": deferred_sha},
        ]

        def handler(request: httpx.Request) -> httpx.Response:
            path = request.url.path
            if path.endswith("/main.py"):
                return httpx.Response(200, content=valid_bytes)
            if path.endswith("/tampered.py"):
                return httpx.Response(200, content=valid_bytes)
            if path.endswith("/blob.dat"):
                return httpx.Response(200, content=binary_bytes)
            if path.endswith("/bad_utf8.txt"):
                return httpx.Response(200, content=invalid_utf8_bytes)
            if path.endswith("/missing_raw.py"):
                return httpx.Response(404)
            if path.endswith("/timeout.py"):
                raise httpx.ReadTimeout("timed out")
            return httpx.Response(200, content=deferred_bytes)

        service = GitHubService(
            settings=_make_settings(max_file_size_bytes=500, max_files=6),
            transport=httpx.MockTransport(handler),
        )
        collection = await service.collect_source_files("acme", "demo", commit_sha, tree)
        diag = collection["diagnostics"]

        # Exact reconciliation invariants (no double-counting)
        self.assertEqual(diag.total_tree_entries, 12)
        self.assertEqual(diag.non_blob_entries, 1)
        self.assertEqual(diag.total_blobs_in_tree, 11)
        self.assertEqual(
            diag.total_blobs_in_tree,
            diag.excluded_by_filter
            + diag.skipped_empty_or_oversized
            + diag.deferred_by_file_limit
            + diag.candidate_files,
        )
        self.assertEqual(
            diag.candidate_files,
            diag.collected_files + diag.failed_or_rejected_files,
        )

        self.assertEqual(diag.excluded_by_filter, 2)
        self.assertEqual(diag.filter_reason_counts["excluded_directory"], 1)
        self.assertEqual(diag.filter_reason_counts["sensitive_file"], 1)
        self.assertEqual(diag.skipped_empty_or_oversized, 2)
        self.assertEqual(diag.deferred_by_file_limit, 1)
        self.assertEqual(diag.collected_files, 1)
        self.assertEqual(diag.failed_or_rejected_files, 5)
        self.assertEqual(diag.collection_reason_counts["empty_file"], 1)
        self.assertEqual(diag.collection_reason_counts["file_too_large"], 1)
        self.assertEqual(diag.collection_reason_counts["sha_mismatch"], 1)
        self.assertEqual(diag.collection_reason_counts["binary_content"], 1)
        self.assertEqual(diag.collection_reason_counts["decode_error"], 1)
        self.assertEqual(diag.collection_reason_counts["http_error"], 1)
        self.assertEqual(diag.collection_reason_counts["request_error"], 1)
        self.assertEqual(collection["skipped_files"], 5)

    async def test_total_size_limit_enforcement(self):
        commit_sha = "c" * 40
        file_a = b"a" * 60
        file_b = b"b" * 60
        sha_a = compute_git_blob_sha(file_a)
        sha_b = compute_git_blob_sha(file_b)

        tree = [
            {"path": "a.txt", "type": "blob", "size": len(file_a), "sha": sha_a},
            {"path": "b.txt", "type": "blob", "size": len(file_b), "sha": sha_b},
        ]

        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.path.endswith("/a.txt"):
                return httpx.Response(200, content=file_a)
            return httpx.Response(200, content=file_b)

        service = GitHubService(
            settings=_make_settings(max_total_size_bytes=100, max_concurrent_requests=1),
            transport=httpx.MockTransport(handler),
        )
        collection = await service.collect_source_files("acme", "demo", commit_sha, tree)
        diag = collection["diagnostics"]

        self.assertEqual(diag.collected_files, 1)
        self.assertEqual(collection["total_size"], 60)
        self.assertEqual(diag.failed_or_rejected_files, 1)
        self.assertEqual(diag.collection_reason_counts["total_size_limit"], 1)

    async def test_error_mapping_exceptions(self):
        cases = [
            (httpx.Response(404), GitHubNotFoundError),
            (httpx.Response(403, headers=_std_rate_headers(remaining=0)), GitHubRateLimitError),
            (httpx.Response(403, headers=_std_rate_headers(remaining=10)), GitHubForbiddenError),
            (httpx.Response(429, headers={"Retry-After": "30"}), GitHubRateLimitError),
            (httpx.Response(503), GitHubUpstreamError),
        ]
        for response, expected_exc in cases:
            with self.subTest(status=response.status_code, exc=expected_exc.__name__):
                service = GitHubService(
                    settings=_make_settings(),
                    transport=httpx.MockTransport(lambda req, r=response: r),
                )
                with self.assertRaises(expected_exc):
                    await service.get_repository("acme", "demo")

        # Timeout
        timeout_service = GitHubService(
            settings=_make_settings(),
            transport=httpx.MockTransport(lambda req: (_ for _ in ()).throw(httpx.ReadTimeout("timeout"))),
        )
        with self.assertRaises(GitHubTimeoutError):
            await timeout_service.get_repository("acme", "demo")

        # Connection error
        conn_service = GitHubService(
            settings=_make_settings(),
            transport=httpx.MockTransport(lambda req: (_ for _ in ()).throw(httpx.ConnectError("down"))),
        )
        with self.assertRaises(GitHubConnectionError):
            await conn_service.get_repository("acme", "demo")


class TestRepositoryAnalyzeRoute(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        fastapi_app.state.rate_limiter.reset()

    async def _post_analyze(self, url: str = "https://github.com/acme/demo") -> httpx.Response:
        transport = httpx.ASGITransport(app=fastapi_app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            return await client.post("/api/repository/analyze", json={"url": url})

    async def test_analyze_endpoint_returns_additive_stage2_fields(self):
        commit_sha = "1" * 40
        tree_sha = "2" * 40
        content = b"def greet():\n    return 'hi'\n"
        blob_sha = compute_git_blob_sha(content)

        def handler(request: httpx.Request) -> httpx.Response:
            url = str(request.url)
            if url == "https://api.github.com/repos/acme/demo":
                return httpx.Response(200, json=_repo_metadata(), headers=_std_rate_headers(55))
            if url == "https://api.github.com/repos/acme/demo/branches/main":
                return httpx.Response(200, json=_branch_payload(commit_sha, tree_sha), headers=_std_rate_headers(54))
            if url == f"https://api.github.com/repos/acme/demo/git/trees/{tree_sha}?recursive=1":
                return httpx.Response(
                    200,
                    json={
                        "sha": tree_sha,
                        "truncated": False,
                        "tree": [{"path": "app.py", "type": "blob", "size": len(content), "sha": blob_sha}],
                    },
                    headers=_std_rate_headers(53),
                )
            return httpx.Response(200, content=content)

        mock_service = GitHubService(settings=_make_settings(), transport=httpx.MockTransport(handler))
        with mock.patch.object(repository_route, "github_service", mock_service):
            response = await self._post_analyze()

        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["repository"], "acme/demo")
        self.assertEqual(data["commit_sha"], commit_sha)
        self.assertEqual(data["tree_sha"], tree_sha)
        self.assertEqual(data["total_files_in_tree"], 1)
        self.assertEqual(data["collected_files"], 1)
        self.assertEqual(data["skipped_files"], 0)
        self.assertEqual(data["rate_limit"]["remaining"], 53)
        self.assertEqual(data["diagnostics"]["collected_files"], 1)

    async def test_analyze_endpoint_truncated_tree_returns_422_with_snapshot_info(self):
        commit_sha = "1" * 40
        tree_sha = "2" * 40

        def handler(request: httpx.Request) -> httpx.Response:
            url = str(request.url)
            if url == "https://api.github.com/repos/acme/demo":
                return httpx.Response(200, json=_repo_metadata(), headers=_std_rate_headers(50))
            if url == "https://api.github.com/repos/acme/demo/branches/main":
                return httpx.Response(200, json=_branch_payload(commit_sha, tree_sha), headers=_std_rate_headers(49))
            return httpx.Response(
                200,
                json={"sha": tree_sha, "truncated": True, "tree": [{"path": "a.py", "type": "blob", "size": 5, "sha": "3" * 40}]},
                headers=_std_rate_headers(48),
            )

        mock_service = GitHubService(settings=_make_settings(), transport=httpx.MockTransport(handler))
        with mock.patch.object(repository_route, "github_service", mock_service):
            response = await self._post_analyze()

        self.assertEqual(response.status_code, 422)
        detail = response.json()["detail"]
        self.assertTrue(detail["truncated"])
        self.assertEqual(detail["commit_sha"], commit_sha)
        self.assertEqual(detail["tree_sha"], tree_sha)

    async def test_analyze_endpoint_maps_github_errors_to_http_statuses(self):
        cases = [
            (httpx.Response(404), 404, None),
            (httpx.Response(403, headers=_std_rate_headers(remaining=0)), 429, None),
            (httpx.Response(403, headers=_std_rate_headers(remaining=5)), 403, None),
            (httpx.Response(429, headers={"Retry-After": "60"}), 429, "60"),
            (httpx.Response(502), 502, None),
        ]
        for upstream_resp, expected_status, expected_retry_after in cases:
            with self.subTest(expected_status=expected_status, retry_after=expected_retry_after):
                mock_service = GitHubService(
                    settings=_make_settings(),
                    transport=httpx.MockTransport(lambda req, r=upstream_resp: r),
                )
                with mock.patch.object(repository_route, "github_service", mock_service):
                    response = await self._post_analyze()
                self.assertEqual(response.status_code, expected_status)
                if expected_retry_after is not None:
                    self.assertEqual(response.headers.get("retry-after"), expected_retry_after)


if __name__ == "__main__":
    unittest.main()
