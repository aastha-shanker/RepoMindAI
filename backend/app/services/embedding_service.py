import asyncio
import random
import re
from typing import Awaitable, Callable, Protocol

import httpx

from app.core.config import Settings, get_settings


_RETRY_DELAY_RE = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*s\s*$", re.IGNORECASE)
_SAFE_METRIC_RE = re.compile(r"^[A-Za-z0-9_./:-]{1,160}$")


class EmbeddingProviderError(Exception):
    """Base error for embedding provider failures."""


class EmbeddingProviderUnavailableError(EmbeddingProviderError):
    """Raised when no embedding provider is configured or credentials are missing."""


class EmbeddingRateLimitError(EmbeddingProviderError):
    """Raised when the embedding provider rejects requests due to rate/quota limits (HTTP 429)."""

    def __init__(
        self,
        message: str,
        *,
        retry_after_seconds: float | None = None,
        quota_metric: str | None = None,
    ):
        super().__init__(message)
        self.message = message
        self.retry_after_seconds = retry_after_seconds
        self.quota_metric = quota_metric


class EmbeddingAuthenticationError(EmbeddingProviderError):
    """Raised when the embedding provider rejects credentials (HTTP 401/403)."""


class EmbeddingBadRequestError(EmbeddingProviderError):
    """Raised when the embedding provider rejects the request payload/model (HTTP 400/404/422)."""


def _parse_retry_after_header(headers: httpx.Headers) -> float | None:
    value = headers.get("retry-after")
    if value is None:
        return None
    try:
        parsed = float(value.strip())
    except ValueError:
        return None
    return parsed if parsed >= 0 else None


def _parse_google_rate_limit_details(response: httpx.Response) -> tuple[float | None, str | None]:
    """Safely extract retryDelay (seconds) and quotaMetric from a Google RPC error JSON body."""
    try:
        payload = response.json()
    except ValueError:
        return None, None

    if not isinstance(payload, dict):
        return None, None

    error_obj = payload.get("error")
    if not isinstance(error_obj, dict):
        return None, None

    details = error_obj.get("details")
    if not isinstance(details, list):
        return None, None

    retry_delay: float | None = None
    quota_metric: str | None = None

    for item in details:
        if not isinstance(item, dict):
            continue
        detail_type = str(item.get("@type", ""))

        if detail_type.endswith("RetryInfo"):
            raw_delay = item.get("retryDelay")
            if isinstance(raw_delay, str):
                match = _RETRY_DELAY_RE.match(raw_delay)
                if match:
                    retry_delay = float(match.group(1))

        elif detail_type.endswith("QuotaFailure") and quota_metric is None:
            violations = item.get("violations")
            if isinstance(violations, list) and violations:
                first = violations[0]
                if isinstance(first, dict):
                    raw_metric = first.get("quotaMetric")
                    if isinstance(raw_metric, str) and _SAFE_METRIC_RE.match(raw_metric.strip()):
                        quota_metric = raw_metric.strip()

    return retry_delay, quota_metric


class EmbeddingProvider(Protocol):
    """Provider-independent interface for text embedding generation."""

    model_name: str

    async def embed_texts(self, texts: list[str]) -> list[list[float]]: ...


class GeminiEmbeddingProvider:
    """Free-tier compatible Gemini REST embedding provider using httpx (no extra SDK)."""

    BASE_URL = "https://generativelanguage.googleapis.com/v1beta"

    def __init__(
        self,
        *,
        api_key: str,
        model: str = "gemini-embedding-001",
        batch_size: int = 16,
        timeout_seconds: float = 30.0,
        max_retries: int = 3,
        retry_max_wait_seconds: float = 65.0,
        min_batch_interval_seconds: float = 1.0,
        transport: httpx.AsyncBaseTransport | None = None,
        sleep_fn: Callable[[float], Awaitable[None]] = asyncio.sleep,
        jitter_fn: Callable[[float, float], float] = random.uniform,
    ):
        if not api_key:
            raise EmbeddingProviderUnavailableError(
                "GEMINI_API_KEY is not configured for Gemini embeddings."
            )
        self._api_key = api_key
        self.model_name = model
        self.batch_size = max(1, batch_size)
        self.timeout_seconds = timeout_seconds
        self.max_retries = max(0, max_retries)
        self.retry_max_wait_seconds = max(0.0, retry_max_wait_seconds)
        self.min_batch_interval_seconds = max(0.0, min_batch_interval_seconds)
        self._transport = transport
        self._sleep = sleep_fn
        self._jitter = jitter_fn

    def _build_rate_limit_error(
        self,
        message: str,
        *,
        retry_after_seconds: float | None,
        quota_metric: str | None,
    ) -> EmbeddingRateLimitError:
        parts = [message]
        if quota_metric:
            parts.append(f"Quota metric: {quota_metric}.")
        if retry_after_seconds is not None:
            parts.append(f"Retry after {retry_after_seconds:.2f}s.")
        return EmbeddingRateLimitError(
            " ".join(parts),
            retry_after_seconds=retry_after_seconds,
            quota_metric=quota_metric,
        )

    async def _post_batch_with_retry(
        self,
        client: httpx.AsyncClient,
        url: str,
        payload: dict,
    ) -> httpx.Response:
        for attempt in range(self.max_retries + 1):
            try:
                response = await client.post(
                    url,
                    headers={"x-goog-api-key": self._api_key},
                    json=payload,
                )
            except httpx.TimeoutException as error:
                raise EmbeddingProviderError("Embedding provider request timed out.") from error
            except httpx.RequestError as error:
                raise EmbeddingProviderError("Could not connect to embedding provider.") from error

            status = response.status_code
            if status == 200:
                return response

            if status == 429:
                header_delay = _parse_retry_after_header(response.headers)
                google_delay, quota_metric = _parse_google_rate_limit_details(response)
                candidates = [d for d in (header_delay, google_delay) if d is not None]
                requested_delay = max(candidates) if candidates else None

                if (
                    requested_delay is not None
                    and requested_delay > self.retry_max_wait_seconds
                ):
                    raise self._build_rate_limit_error(
                        (
                            "Embedding provider rate limit exceeded and requested retry delay "
                            f"exceeds maximum wait ({self.retry_max_wait_seconds:.1f}s)."
                        ),
                        retry_after_seconds=requested_delay,
                        quota_metric=quota_metric,
                    )

                if attempt >= self.max_retries:
                    raise self._build_rate_limit_error(
                        "Embedding provider rate limit exceeded after exhausting retries.",
                        retry_after_seconds=requested_delay,
                        quota_metric=quota_metric,
                    )

                jitter = max(0.0, float(self._jitter(0.0, 0.5)))
                if requested_delay is not None:
                    wait_seconds = min(self.retry_max_wait_seconds, requested_delay + jitter)
                else:
                    wait_seconds = min(self.retry_max_wait_seconds, (2 ** attempt) + jitter)

                await self._sleep(wait_seconds)
                continue

            if status in {401, 403}:
                raise EmbeddingAuthenticationError(
                    f"Embedding provider authentication failed (HTTP {status})."
                )

            if status in {400, 404, 422}:
                raise EmbeddingBadRequestError(
                    f"Embedding provider rejected the request (HTTP {status})."
                )

            raise EmbeddingProviderError(
                f"Embedding provider returned HTTP {status}."
            )

        raise EmbeddingRateLimitError("Embedding provider rate limit exceeded.")

    async def embed_texts(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []

        url = f"{self.BASE_URL}/models/{self.model_name}:batchEmbedContents"
        all_vectors: list[list[float]] = []

        async with httpx.AsyncClient(
            timeout=self.timeout_seconds,
            transport=self._transport,
        ) as client:
            for batch_index, start in enumerate(range(0, len(texts), self.batch_size)):
                if batch_index > 0 and self.min_batch_interval_seconds > 0:
                    await self._sleep(self.min_batch_interval_seconds)

                batch = texts[start : start + self.batch_size]
                payload = {
                    "requests": [
                        {
                            "model": f"models/{self.model_name}",
                            "content": {"parts": [{"text": text}]},
                        }
                        for text in batch
                    ]
                }
                response = await self._post_batch_with_retry(client, url, payload)

                try:
                    data = response.json()
                    embeddings = data["embeddings"]
                    vectors = [item["values"] for item in embeddings]
                except (ValueError, KeyError, TypeError) as error:
                    raise EmbeddingProviderError(
                        "Embedding provider returned an unexpected response format."
                    ) from error

                if len(vectors) != len(batch):
                    raise EmbeddingProviderError(
                        "Embedding provider returned an unexpected number of vectors."
                    )

                all_vectors.extend(vectors)

        return all_vectors


def create_embedding_provider(settings: Settings | None = None) -> EmbeddingProvider:
    """Factory resolving the configured embedding provider without exposing secrets."""
    cfg = settings or get_settings()
    provider = cfg.embedding_provider.strip().lower()

    if provider in {"none", "disabled", ""}:
        raise EmbeddingProviderUnavailableError("Embedding provider is disabled.")

    if provider == "gemini":
        if not cfg.gemini_api_key:
            raise EmbeddingProviderUnavailableError(
                "GEMINI_API_KEY is not configured. Set it to enable Gemini embeddings."
            )
        return GeminiEmbeddingProvider(
            api_key=cfg.gemini_api_key,
            model=cfg.embedding_model,
            batch_size=cfg.embedding_batch_size,
            timeout_seconds=cfg.embedding_timeout_seconds,
            max_retries=cfg.embedding_max_retries,
            retry_max_wait_seconds=cfg.embedding_retry_max_wait_seconds,
            min_batch_interval_seconds=cfg.embedding_min_batch_interval_seconds,
        )

    raise EmbeddingProviderUnavailableError(
        f"Unsupported embedding provider configured: '{cfg.embedding_provider}'."
    )
