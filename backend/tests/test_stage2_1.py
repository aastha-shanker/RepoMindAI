import os
import unittest
from unittest import mock

import app.api
import app.api.routes
from app.api.routes.repository import parse_github_url
from app.core.config import Settings, get_settings
from app.main import app as fastapi_app
from app.models.repository import (
    AnalyzeRepositoryResponse,
    CollectionDiagnostics,
    RateLimitInfo,
    SkippedFileEntry,
)
from app.models.repository_file import RepositoryFile


class TestPackageImports(unittest.TestCase):
    def test_explicit_packages_have_init_file(self):
        self.assertTrue(app.api.__file__.endswith("__init__.py"))
        self.assertTrue(app.api.routes.__file__.endswith("__init__.py"))

    def test_fastapi_app_imports(self):
        self.assertEqual(fastapi_app.title, "RepoMind AI")


class TestParseGitHubUrl(unittest.TestCase):
    def test_valid_urls(self):
        cases = [
            ("https://github.com/fastapi/fastapi", ("fastapi", "fastapi")),
            ("https://github.com/fastapi/fastapi/", ("fastapi", "fastapi")),
            ("http://github.com/owner/repo.git", ("owner", "repo")),
            ("https://github.com/my-org_1/my.repo-2/", ("my-org_1", "my.repo-2")),
        ]
        for url, expected in cases:
            with self.subTest(url=url):
                self.assertEqual(parse_github_url(url), expected)

    def test_invalid_urls(self):
        invalid_urls = [
            "https://gitlab.com/owner/repo",
            "https://github.com/owner/repo//",
            "https://github.com/owner/repo/tree/main",
            "https://github.com/owner/repo?tab=readme",
            "https://github.com/owner/repo#readme",
            "https://github.com/owner/.git",
            "https://github.com/owner/.git/",
            "https://github.com/./repo",
            "https://github.com/../repo",
            "https://github.com/owner/.",
            "https://github.com/owner/..",
            "https://github.com/owner/..git",
            "https://github.com/only-owner",
        ]
        for url in invalid_urls:
            with self.subTest(url=url):
                with self.assertRaises(ValueError):
                    parse_github_url(url)


class TestSettings(unittest.TestCase):
    def test_defaults(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            settings = Settings(_env_file=None)
            self.assertEqual(settings.github_api_base_url, "https://api.github.com")
            self.assertEqual(
                settings.github_raw_base_url, "https://raw.githubusercontent.com"
            )
            self.assertIsNone(settings.github_token)
            self.assertEqual(settings.max_file_size_bytes, 500 * 1024)
            self.assertEqual(settings.max_total_size_bytes, 5 * 1024 * 1024)
            self.assertEqual(settings.max_files, 30)
            self.assertEqual(settings.max_concurrent_requests, 8)
            self.assertEqual(settings.max_skipped_samples, 50)

    def test_env_overrides_without_dotenv_file(self):
        env = {
            "GITHUB_TOKEN": "test-token",
            "MAX_FILES": "12",
            "GITHUB_TIMEOUT_SECONDS": "15.5",
        }
        with mock.patch.dict(os.environ, env, clear=True):
            settings = Settings(_env_file=None)
            self.assertEqual(settings.github_token, "test-token")
            self.assertEqual(settings.max_files, 12)
            self.assertEqual(settings.github_timeout_seconds, 15.5)

    def test_get_settings_returns_settings_instance(self):
        get_settings.cache_clear()
        settings = get_settings()
        self.assertIsInstance(settings, Settings)


class TestRepositoryModels(unittest.TestCase):
    def test_analyze_response_preserves_existing_fields_and_adds_stage2_fields(self):
        sample_file = RepositoryFile(
            path="README.md",
            content="# Hello\n",
            size=8,
            sha="a" * 40,
            language="markdown",
            file_type="documentation",
        )
        diagnostics = CollectionDiagnostics(
            total_tree_entries=10,
            total_blobs_in_tree=7,
            non_blob_entries=3,
            excluded_by_filter=2,
            filter_reason_counts={"excluded_directory": 2},
            skipped_empty_or_oversized=1,
            deferred_by_file_limit=1,
            candidate_files=3,
            collected_files=1,
            failed_or_rejected_files=2,
            collection_reason_counts={"binary_content": 2},
            skipped_samples=[
                SkippedFileEntry(path="img.png", reason="binary_content")
            ],
            truncated=False,
        )
        rate_limit = RateLimitInfo(
            limit=60,
            remaining=57,
            reset_at=1700000000,
            retry_after_seconds=None,
        )
        response = AnalyzeRepositoryResponse(
            message="Repository source collected successfully",
            repository="owner/repo",
            description="Sample repo",
            language="Python",
            stars=42,
            default_branch="main",
            total_files_in_tree=10,
            collected_files=1,
            total_source_size_bytes=8,
            skipped_files=2,
            source_files=[sample_file],
            commit_sha="b" * 40,
            tree_sha="c" * 40,
            diagnostics=diagnostics,
            rate_limit=rate_limit,
        )

        payload = response.model_dump()
        for existing_key in (
            "message",
            "repository",
            "description",
            "language",
            "stars",
            "default_branch",
            "total_files_in_tree",
            "collected_files",
            "total_source_size_bytes",
            "skipped_files",
            "source_files",
        ):
            self.assertIn(existing_key, payload)

        self.assertEqual(payload["commit_sha"], "b" * 40)
        self.assertEqual(payload["tree_sha"], "c" * 40)
        self.assertEqual(payload["diagnostics"]["total_blobs_in_tree"], 7)
        self.assertEqual(payload["rate_limit"]["remaining"], 57)

    def test_analyze_response_allows_omitted_stage2_fields(self):
        response = AnalyzeRepositoryResponse(
            message="ok",
            repository="owner/repo",
            stars=0,
            default_branch="main",
            total_files_in_tree=0,
            collected_files=0,
            total_source_size_bytes=0,
            skipped_files=0,
            source_files=[],
        )
        self.assertIsNone(response.commit_sha)
        self.assertIsNone(response.tree_sha)
        self.assertIsNone(response.diagnostics)
        self.assertIsNone(response.rate_limit)


class TestCORSConfiguration(unittest.IsolatedAsyncioTestCase):
    async def test_cors_allows_configured_origin_and_blocks_unknown_origin(self):
        import httpx

        transport = httpx.ASGITransport(app=fastapi_app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            allowed = await client.options(
                "/api/repository/snapshots",
                headers={
                    "Origin": "http://localhost:5173",
                    "Access-Control-Request-Method": "GET",
                },
            )
            self.assertEqual(allowed.status_code, 200)
            self.assertEqual(
                allowed.headers.get("access-control-allow-origin"),
                "http://localhost:5173",
            )

            disallowed = await client.options(
                "/api/repository/snapshots",
                headers={
                    "Origin": "https://evil.example.com",
                    "Access-Control-Request-Method": "GET",
                },
            )
            self.assertIsNone(disallowed.headers.get("access-control-allow-origin"))


if __name__ == "__main__":
    unittest.main()
