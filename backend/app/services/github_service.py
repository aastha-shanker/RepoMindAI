import asyncio
import hashlib
import re
from urllib.parse import quote

import httpx
from pygments.lexers import (
    get_lexer_for_filename,
    guess_lexer_for_filename,
)
from pygments.util import ClassNotFound

from app.core.config import Settings, get_settings
from app.models.repository import (
    CollectionDiagnostics,
    RateLimitInfo,
    SkippedFileEntry,
)
from app.models.repository_file import RepositoryFile
from app.services.file_filter import FileFilter


def compute_git_blob_sha(content: bytes) -> str:
    """Compute the Git SHA-1 object ID for a blob."""
    header = b"blob " + str(len(content)).encode("ascii") + b"\0"
    return hashlib.sha1(header + content).hexdigest()


def _parse_int_header(headers: httpx.Headers, name: str) -> int | None:
    value = headers.get(name)
    if value is None:
        return None
    try:
        return int(value.strip())
    except ValueError:
        return None


def parse_rate_limit_headers(headers: httpx.Headers) -> RateLimitInfo | None:
    """Extract GitHub rate-limit metadata from HTTP response headers."""
    limit = _parse_int_header(headers, "x-ratelimit-limit")
    remaining = _parse_int_header(headers, "x-ratelimit-remaining")
    reset_at = _parse_int_header(headers, "x-ratelimit-reset")
    retry_after = _parse_int_header(headers, "retry-after")

    if all(v is None for v in (limit, remaining, reset_at, retry_after)):
        return None

    return RateLimitInfo(
        limit=limit,
        remaining=remaining,
        reset_at=reset_at,
        retry_after_seconds=retry_after,
    )


class GitHubServiceError(Exception):
    """Base structured exception for GitHub service failures."""

    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        rate_limit: RateLimitInfo | None = None,
    ):
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.rate_limit = rate_limit


class GitHubNotFoundError(GitHubServiceError):
    """Raised when a repository, branch, or tree reference is not found (HTTP 404)."""


class GitHubRateLimitError(GitHubServiceError):
    """Raised when GitHub rate limits are exhausted (HTTP 429 or 403 remaining=0)."""


class GitHubForbiddenError(GitHubServiceError):
    """Raised when GitHub denies access for non-rate-limit reasons (HTTP 403)."""


class GitHubUpstreamError(GitHubServiceError):
    """Raised when GitHub returns an upstream 5xx or malformed/unexpected response."""


class GitHubTimeoutError(GitHubServiceError):
    """Raised when a GitHub request times out."""


class GitHubConnectionError(GitHubServiceError):
    """Raised when a connection to GitHub fails."""


class GitHubService:
    """Deterministic, language-agnostic GitHub repository ingestion service."""

    PRIORITY_FILENAMES = frozenset(
        {
            "readme.md",
            "pyproject.toml",
            "package.json",
            "cargo.toml",
            "go.mod",
            "pom.xml",
        }
    )

    def __init__(
        self,
        settings: Settings | None = None,
        file_filter: FileFilter | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        self.settings = settings or get_settings()
        self.file_filter = file_filter or FileFilter()
        self._transport = transport

    @property
    def BASE_URL(self) -> str:
        return self.settings.github_api_base_url.rstrip("/")

    @property
    def RAW_BASE_URL(self) -> str:
        return self.settings.github_raw_base_url.rstrip("/")

    @property
    def MAX_FILE_SIZE(self) -> int:
        return self.settings.max_file_size_bytes

    @property
    def MAX_TOTAL_SIZE(self) -> int:
        return self.settings.max_total_size_bytes

    @property
    def MAX_FILES(self) -> int:
        return self.settings.max_files

    @property
    def MAX_CONCURRENT_REQUESTS(self) -> int:
        return self.settings.max_concurrent_requests

    def _build_api_headers(self) -> dict[str, str]:
        headers = {
            "Accept": "application/vnd.github+json",
            "User-Agent": self.settings.github_user_agent,
            "X-GitHub-Api-Version": "2022-11-28",
        }
        if self.settings.github_token:
            headers["Authorization"] = f"Bearer {self.settings.github_token}"
        return headers

    def _build_raw_headers(self) -> dict[str, str]:
        return {
            "User-Agent": self.settings.github_user_agent,
        }

    def create_client(self, timeout: float | None = None) -> httpx.AsyncClient:
        """Create an httpx.AsyncClient configured with project defaults."""
        return httpx.AsyncClient(
            timeout=timeout if timeout is not None else self.settings.github_timeout_seconds,
            follow_redirects=True,
            transport=self._transport,
        )

    def _raise_for_api_error(self, response: httpx.Response, context: str) -> None:
        status = response.status_code
        if 200 <= status < 300:
            return

        rate_limit = parse_rate_limit_headers(response.headers)

        if status == 404:
            raise GitHubNotFoundError(
                f"GitHub resource not found while {context}.",
                status_code=status,
                rate_limit=rate_limit,
            )

        if status == 429:
            detail = f"GitHub rate limit exceeded while {context}."
            if rate_limit and rate_limit.retry_after_seconds is not None:
                detail += f" Retry after {rate_limit.retry_after_seconds} seconds."
            raise GitHubRateLimitError(
                detail,
                status_code=status,
                rate_limit=rate_limit,
            )

        if status == 403:
            if rate_limit and rate_limit.remaining == 0:
                raise GitHubRateLimitError(
                    f"GitHub API rate limit exhausted while {context}.",
                    status_code=status,
                    rate_limit=rate_limit,
                )
            raise GitHubForbiddenError(
                f"GitHub access denied while {context}.",
                status_code=status,
                rate_limit=rate_limit,
            )

        raise GitHubUpstreamError(
            f"GitHub returned HTTP {status} while {context}.",
            status_code=status,
            rate_limit=rate_limit,
        )

    async def _api_get_json(
        self,
        url: str,
        *,
        context: str,
        client: httpx.AsyncClient | None = None,
        timeout: float | None = None,
    ) -> tuple[dict, RateLimitInfo | None]:
        async def _execute(active_client: httpx.AsyncClient) -> tuple[dict, RateLimitInfo | None]:
            try:
                response = await active_client.get(
                    url,
                    headers=self._build_api_headers(),
                    timeout=timeout if timeout is not None else self.settings.github_timeout_seconds,
                )
            except httpx.TimeoutException as error:
                raise GitHubTimeoutError(
                    f"Timed out contacting GitHub while {context}."
                ) from error
            except httpx.RequestError as error:
                raise GitHubConnectionError(
                    f"Could not connect to GitHub while {context}."
                ) from error

            self._raise_for_api_error(response, context)
            rate_limit = parse_rate_limit_headers(response.headers)

            try:
                payload = response.json()
            except ValueError as error:
                raise GitHubUpstreamError(
                    f"GitHub returned invalid JSON while {context}.",
                    status_code=response.status_code,
                    rate_limit=rate_limit,
                ) from error

            return payload, rate_limit

        if client is not None:
            return await _execute(client)

        async with self.create_client(timeout=timeout) as owned_client:
            return await _execute(owned_client)

    def should_exclude(self, path: str) -> bool:
        """Delegate path filtering to the language-agnostic FileFilter."""
        return self.file_filter.should_exclude(path)

    def detect_file_type(
        self,
        path: str,
        content: str,
    ) -> tuple[str, str]:
        """Best-effort language detection and broad file classification.

        Independent of file eligibility: unknown languages remain valid text files.
        """
        language = "unknown"

        try:
            lexer = get_lexer_for_filename(path)
        except ClassNotFound:
            try:
                lexer = guess_lexer_for_filename(path, content)
            except ClassNotFound:
                lexer = None

        if lexer is not None:
            language = lexer.name.lower()

        lower_path = path.lower()
        if lower_path.endswith((".md", ".mdx", ".rst", ".txt")):
            file_type = "documentation"
        elif lower_path.endswith((".json", ".yaml", ".yml", ".toml", ".ini")):
            file_type = "configuration"
        elif language != "unknown":
            file_type = "source_code"
        else:
            file_type = "text"

        return language, file_type

    async def get_repository(
        self,
        owner: str,
        repo: str,
        *,
        client: httpx.AsyncClient | None = None,
    ) -> tuple[dict, RateLimitInfo | None]:
        url = f"{self.BASE_URL}/repos/{quote(owner, safe='')}/{quote(repo, safe='')}"
        return await self._api_get_json(
            url,
            context="fetching repository metadata",
            client=client,
        )

    async def resolve_branch_commit(
        self,
        owner: str,
        repo: str,
        branch: str,
        *,
        client: httpx.AsyncClient | None = None,
    ) -> tuple[str, str, RateLimitInfo | None]:
        """Resolve a mutable branch name to immutable (commit_sha, tree_sha)."""
        url = (
            f"{self.BASE_URL}/repos/{quote(owner, safe='')}/{quote(repo, safe='')}"
            f"/branches/{quote(branch, safe='')}"
        )
        data, rate_limit = await self._api_get_json(
            url,
            context=f"resolving branch '{branch}'",
            client=client,
        )

        commit_obj = data.get("commit") if isinstance(data, dict) else None
        commit_sha = commit_obj.get("sha") if isinstance(commit_obj, dict) else None
        nested_commit = commit_obj.get("commit") if isinstance(commit_obj, dict) else None
        tree_obj = nested_commit.get("tree") if isinstance(nested_commit, dict) else None
        tree_sha = tree_obj.get("sha") if isinstance(tree_obj, dict) else None

        if not commit_sha or not tree_sha:
            raise GitHubUpstreamError(
                f"GitHub did not return valid commit/tree SHAs for branch '{branch}'.",
                rate_limit=rate_limit,
            )

        return commit_sha, tree_sha, rate_limit

    async def resolve_commit(
        self,
        owner: str,
        repo: str,
        commit_sha: str,
        *,
        client: httpx.AsyncClient | None = None,
    ) -> tuple[str, str, RateLimitInfo | None]:
        """Resolve and validate a specific commit SHA against the repository."""
        cleaned = commit_sha.strip()
        if not re.fullmatch(r"[0-9a-fA-F]{7,40}", cleaned):
            raise ValueError("Invalid commit SHA. Expected 7 to 40 hexadecimal characters.")

        url = (
            f"{self.BASE_URL}/repos/{quote(owner, safe='')}/{quote(repo, safe='')}"
            f"/commits/{quote(cleaned, safe='')}"
        )
        data, rate_limit = await self._api_get_json(
            url,
            context=f"resolving commit '{cleaned}'",
            client=client,
        )

        resolved_sha = data.get("sha") if isinstance(data, dict) else None
        nested_commit = data.get("commit") if isinstance(data, dict) else None
        tree_obj = nested_commit.get("tree") if isinstance(nested_commit, dict) else None
        tree_sha = tree_obj.get("sha") if isinstance(tree_obj, dict) else None

        if not resolved_sha or not tree_sha:
            raise GitHubUpstreamError(
                f"GitHub did not return valid commit/tree SHAs for commit '{cleaned}'.",
                rate_limit=rate_limit,
            )

        return resolved_sha, tree_sha, rate_limit

    async def get_repository_tree(
        self,
        owner: str,
        repo: str,
        tree_sha: str,
        *,
        client: httpx.AsyncClient | None = None,
    ) -> tuple[dict, RateLimitInfo | None]:
        """Retrieve a recursive Git tree pinned to an immutable tree SHA."""
        url = (
            f"{self.BASE_URL}/repos/{quote(owner, safe='')}/{quote(repo, safe='')}"
            f"/git/trees/{quote(tree_sha, safe='')}?recursive=1"
        )
        return await self._api_get_json(
            url,
            context=f"fetching repository tree '{tree_sha}'",
            client=client,
            timeout=self.settings.github_tree_timeout_seconds,
        )

    def _record_skip(
        self,
        samples: list[SkippedFileEntry],
        path: str,
        reason: str,
        detail: str | None = None,
    ) -> None:
        if len(samples) < self.settings.max_skipped_samples:
            samples.append(SkippedFileEntry(path=path, reason=reason, detail=detail))

    @staticmethod
    def _increment(counter: dict[str, int], key: str) -> None:
        counter[key] = counter.get(key, 0) + 1

    async def collect_source_files(
        self,
        owner: str,
        repo: str,
        commit_sha: str,
        tree: list,
        *,
        client: httpx.AsyncClient | None = None,
        truncated: bool = False,
    ) -> dict:
        """Fetch and verify source files pinned to commit_sha with structured diagnostics."""
        total_tree_entries = len(tree)
        total_blobs_in_tree = 0
        non_blob_entries = 0
        excluded_by_filter = 0
        filter_reason_counts: dict[str, int] = {}
        skipped_empty_or_oversized = 0
        collection_reason_counts: dict[str, int] = {}
        skipped_samples: list[SkippedFileEntry] = []

        eligible_items: list[dict] = []

        for item in tree:
            if item.get("type") != "blob":
                non_blob_entries += 1
                continue

            total_blobs_in_tree += 1
            path = item.get("path", "")
            size = item.get("size", 0)

            decision = self.file_filter.evaluate(path)
            if decision.exclude:
                excluded_by_filter += 1
                reason_key = decision.reason or "excluded_by_filter"
                self._increment(filter_reason_counts, reason_key)
                self._record_skip(skipped_samples, path, "excluded_by_filter", reason_key)
                continue

            if size is None or size <= 0:
                skipped_empty_or_oversized += 1
                self._increment(collection_reason_counts, "empty_file")
                self._record_skip(skipped_samples, path, "empty_file")
                continue

            if size > self.MAX_FILE_SIZE:
                skipped_empty_or_oversized += 1
                self._increment(collection_reason_counts, "file_too_large")
                self._record_skip(
                    skipped_samples,
                    path,
                    "file_too_large",
                    f"size={size} exceeds max={self.MAX_FILE_SIZE}",
                )
                continue

            eligible_items.append(item)

        eligible_items.sort(
            key=lambda item: (
                0 if item["path"].split("/")[-1].lower() in self.PRIORITY_FILENAMES else 1,
                item["path"].count("/"),
                item["path"].lower(),
            )
        )

        candidates = eligible_items[: self.MAX_FILES]
        deferred_items = eligible_items[self.MAX_FILES :]
        deferred_by_file_limit = len(deferred_items)
        for item in deferred_items:
            self._record_skip(
                skipped_samples,
                item["path"],
                "file_limit_deferred",
                f"exceeded max_files={self.MAX_FILES}",
            )

        collected_files: list[RepositoryFile] = []
        total_size = 0
        failed_or_rejected_files = 0
        budget_lock = asyncio.Lock()
        semaphore = asyncio.Semaphore(self.MAX_CONCURRENT_REQUESTS)

        encoded_owner = quote(owner, safe="")
        encoded_repo = quote(repo, safe="")
        encoded_commit = quote(commit_sha, safe="")
        raw_headers = self._build_raw_headers()

        async def _fetch_candidate(
            active_client: httpx.AsyncClient,
            item: dict,
        ) -> tuple[RepositoryFile | None, str | None, str | None]:
            path = item["path"]
            expected_sha = item.get("sha")
            declared_size = item.get("size", 0)

            async with semaphore:
                async with budget_lock:
                    if total_size >= self.MAX_TOTAL_SIZE:
                        return None, "total_size_limit", "collection size budget reached"
                    if total_size + declared_size > self.MAX_TOTAL_SIZE:
                        return (
                            None,
                            "total_size_limit",
                            f"declared size={declared_size} exceeds remaining budget",
                        )

                encoded_path = quote(path, safe="/")
                url = (
                    f"{self.RAW_BASE_URL}/{encoded_owner}/{encoded_repo}"
                    f"/{encoded_commit}/{encoded_path}"
                )

                try:
                    response = await active_client.get(
                        url,
                        headers=raw_headers,
                        timeout=self.settings.github_timeout_seconds,
                    )
                except httpx.TimeoutException:
                    return None, "request_error", "timeout"
                except httpx.RequestError:
                    return None, "request_error", "connection error"

                if response.status_code != 200:
                    return None, "http_error", f"HTTP {response.status_code}"

                raw_content = response.content

                if len(raw_content) == 0:
                    return None, "empty_file", "empty downloaded content"

                if len(raw_content) > self.MAX_FILE_SIZE:
                    return (
                        None,
                        "file_too_large",
                        f"downloaded size={len(raw_content)} exceeds max={self.MAX_FILE_SIZE}",
                    )

                actual_sha = compute_git_blob_sha(raw_content)
                if not expected_sha or actual_sha != expected_sha:
                    return None, "sha_mismatch", "Git blob SHA-1 mismatch"

                if b"\x00" in raw_content:
                    return None, "binary_content", "NUL byte detected"

                try:
                    content = raw_content.decode("utf-8")
                except UnicodeDecodeError:
                    return None, "decode_error", "invalid UTF-8"

                language, file_type = self.detect_file_type(path, content)

                return (
                    RepositoryFile(
                        path=path,
                        content=content,
                        size=len(raw_content),
                        sha=actual_sha,
                        language=language,
                        file_type=file_type,
                    ),
                    None,
                    None,
                )

        async def _run_collection(active_client: httpx.AsyncClient) -> None:
            nonlocal total_size, failed_or_rejected_files

            results = await asyncio.gather(
                *(_fetch_candidate(active_client, item) for item in candidates)
            )

            for item, (repo_file, reason, detail) in zip(candidates, results):
                if repo_file is None:
                    failed_or_rejected_files += 1
                    reason_key = reason or "request_error"
                    self._increment(collection_reason_counts, reason_key)
                    self._record_skip(skipped_samples, item["path"], reason_key, detail)
                    continue

                if total_size + repo_file.size > self.MAX_TOTAL_SIZE:
                    failed_or_rejected_files += 1
                    self._increment(collection_reason_counts, "total_size_limit")
                    self._record_skip(
                        skipped_samples,
                        repo_file.path,
                        "total_size_limit",
                        f"size={repo_file.size} exceeds remaining budget",
                    )
                    continue

                collected_files.append(repo_file)
                total_size += repo_file.size

        if client is not None:
            await _run_collection(client)
        else:
            async with self.create_client() as owned_client:
                await _run_collection(owned_client)

        diagnostics = CollectionDiagnostics(
            total_tree_entries=total_tree_entries,
            total_blobs_in_tree=total_blobs_in_tree,
            non_blob_entries=non_blob_entries,
            excluded_by_filter=excluded_by_filter,
            filter_reason_counts=filter_reason_counts,
            skipped_empty_or_oversized=skipped_empty_or_oversized,
            deferred_by_file_limit=deferred_by_file_limit,
            candidate_files=len(candidates),
            collected_files=len(collected_files),
            failed_or_rejected_files=failed_or_rejected_files,
            collection_reason_counts=collection_reason_counts,
            skipped_samples=skipped_samples,
            truncated=truncated,
        )

        return {
            "files": collected_files,
            "total_files": len(collected_files),
            "total_size": total_size,
            "skipped_files": len(candidates) - len(collected_files),
            "diagnostics": diagnostics,
        }

    async def ingest_repository(
        self,
        owner: str,
        repo: str,
        *,
        commit_sha: str | None = None,
    ) -> dict:
        """Execute a full snapshot-consistent ingestion using one shared AsyncClient."""
        async with self.create_client() as client:
            metadata, rl_meta = await self.get_repository(owner, repo, client=client)

            if commit_sha:
                resolved_commit_sha, tree_sha, rl_ref = await self.resolve_commit(
                    owner, repo, commit_sha, client=client
                )
            else:
                default_branch = metadata["default_branch"]
                resolved_commit_sha, tree_sha, rl_ref = await self.resolve_branch_commit(
                    owner, repo, default_branch, client=client
                )

            tree, rl_tree = await self.get_repository_tree(
                owner, repo, tree_sha, client=client
            )

            last_rate_limit = rl_tree or rl_ref or rl_meta
            truncated = bool(tree.get("truncated", False))
            tree_entries = tree.get("tree", [])

            if truncated:
                return {
                    "metadata": metadata,
                    "commit_sha": resolved_commit_sha,
                    "tree_sha": tree.get("sha") or tree_sha,
                    "tree_entries": tree_entries,
                    "truncated": True,
                    "collection": None,
                    "rate_limit": last_rate_limit,
                }

            collection = await self.collect_source_files(
                owner=owner,
                repo=repo,
                commit_sha=resolved_commit_sha,
                tree=tree_entries,
                client=client,
                truncated=False,
            )

            return {
                "metadata": metadata,
                "commit_sha": resolved_commit_sha,
                "tree_sha": tree.get("sha") or tree_sha,
                "tree_entries": tree_entries,
                "truncated": False,
                "collection": collection,
                "rate_limit": last_rate_limit,
            }
