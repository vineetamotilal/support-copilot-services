import asyncio
import time
from typing import Protocol

import httpx

from ..config import AppSettings
from ..exceptions import LLMRateLimitError, LLMTimeoutError, LLMUpstreamError
from .retry import compute_backoff_seconds


class EmbeddingClient(Protocol):
    async def embed_texts(self, texts: list[str]) -> list[list[float]]: ...

    async def embed_query(self, text: str) -> list[float]: ...


class OpenAICompatibleEmbeddingClient:
    def __init__(
        self,
        http_client: httpx.AsyncClient,
        settings: AppSettings,
        batch_size: int = 32,
    ) -> None:
        if batch_size <= 0:
            raise ValueError("batch_size must be greater than zero")
        self._http_client = http_client
        self._settings = settings
        self._batch_size = batch_size

    async def embed_texts(self, texts: list[str]) -> list[list[float]]:
        vectors: list[list[float]] = []
        for start in range(0, len(texts), self._batch_size):
            batch = texts[start : start + self._batch_size]
            vectors.extend(await self._embed_batch(batch))
        return vectors

    async def embed_query(self, text: str) -> list[float]:
        vectors = await self._embed_batch([text])
        return vectors[0]

    async def _embed_batch(self, texts: list[str]) -> list[list[float]]:
        started_at = time.perf_counter()
        endpoint = f"{self._settings.llm_base_url.rstrip('/')}/embeddings"
        headers = {
            "Authorization": (
                f"Bearer {self._settings.llm_api_key.get_secret_value()}"
            ),
            "Content-Type": "application/json",
        }
        request_body = {
            "model": self._settings.embedding_model,
            "input": texts,
        }

        for attempt in range(1, self._settings.llm_max_attempts + 1):
            try:
                response = await self._http_client.post(
                    endpoint,
                    headers=headers,
                    json=request_body,
                )
            except httpx.TimeoutException as exc:
                if attempt < self._settings.llm_max_attempts:
                    await asyncio.sleep(compute_backoff_seconds(attempt - 1))
                    continue
                raise LLMTimeoutError(
                    "Embedding request timed out",
                    attempts=attempt,
                    latency_ms=(time.perf_counter() - started_at) * 1000,
                ) from exc
            except httpx.ConnectError as exc:
                if attempt < self._settings.llm_max_attempts:
                    await asyncio.sleep(compute_backoff_seconds(attempt - 1))
                    continue
                raise LLMUpstreamError(
                    "Unable to connect to embedding provider",
                    attempts=attempt,
                    latency_ms=(time.perf_counter() - started_at) * 1000,
                ) from exc

            if response.status_code == 429:
                if attempt < self._settings.llm_max_attempts:
                    await asyncio.sleep(
                        compute_backoff_seconds(
                            attempt - 1,
                            retry_after=response.headers.get("Retry-After"),
                        )
                    )
                    continue
                raise LLMRateLimitError(
                    "Embedding provider rate limit exceeded",
                    attempts=attempt,
                    latency_ms=(time.perf_counter() - started_at) * 1000,
                )

            if 500 <= response.status_code < 600:
                if attempt < self._settings.llm_max_attempts:
                    await asyncio.sleep(compute_backoff_seconds(attempt - 1))
                    continue
                raise LLMUpstreamError(
                    f"Embedding provider returned HTTP {response.status_code}",
                    attempts=attempt,
                    latency_ms=(time.perf_counter() - started_at) * 1000,
                )

            if response.status_code != 200:
                raise LLMUpstreamError(
                    f"Embedding provider rejected request with HTTP {response.status_code}",
                    attempts=attempt,
                    latency_ms=(time.perf_counter() - started_at) * 1000,
                )

            return self._parse_response(response)

        raise RuntimeError("Embedding request loop exited without a result")

    def _parse_response(self, response: httpx.Response) -> list[list[float]]:
        try:
            payload = response.json()
        except ValueError as exc:
            raise LLMUpstreamError("Embedding provider returned invalid JSON") from exc

        data = payload.get("data") if isinstance(payload, dict) else None
        if not isinstance(data, list):
            raise LLMUpstreamError("Embedding provider returned invalid data")

        try:
            ordered = sorted(data, key=lambda item: item["index"])
            vectors = [item["embedding"] for item in ordered]
        except (KeyError, TypeError) as exc:
            raise LLMUpstreamError(
                "Embedding provider returned invalid vectors"
            ) from exc

        if len(vectors) != len(data):
            raise LLMUpstreamError("Embedding provider returned incomplete vectors")
        if not all(isinstance(vector, list) for vector in vectors):
            raise LLMUpstreamError("Embedding provider returned invalid vectors")
        if any(
            len(vector) != self._settings.embedding_dimensions
            for vector in vectors
        ):
            raise LLMUpstreamError(
                "Embedding provider returned a vector with an unexpected dimension"
            )
        return vectors
