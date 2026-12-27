import asyncio
import json
import time
from typing import Protocol

import httpx
from pydantic import BaseModel, ValidationError

from ..config import AppSettings
from ..exceptions import (
    LLMRateLimitError,
    LLMSchemaValidationError,
    LLMServiceError,
    LLMTimeoutError,
    LLMUpstreamError,
)
from ..schemas.llm import LLMCallResult
from .retry import compute_backoff_seconds


class LLMClient(Protocol):
    async def complete_json(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        response_model: type[BaseModel],
        temperature: float = 0.0,
    ) -> LLMCallResult: ...


class OpenAICompatibleLLMClient:
    def __init__(
        self, http_client: httpx.AsyncClient, settings: AppSettings
    ) -> None:
        self._http_client = http_client
        self._settings = settings

    async def complete_json(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        response_model: type[BaseModel],
        temperature: float = 0.0,
    ) -> LLMCallResult:
        started_at = time.perf_counter()
        schema = json.dumps(response_model.model_json_schema())
        request_body = {
            "model": self._settings.llm_model,
            "messages": [
                {
                    "role": "system",
                    "content": (
                        f"{system_prompt}\n\n"
                        "Return a JSON object matching this JSON Schema:\n"
                        f"{schema}"
                    ),
                },
                {"role": "user", "content": user_prompt},
            ],
            "temperature": temperature,
            "response_format": {"type": "json_object"},
        }
        headers = {
            "Authorization": (
                f"Bearer {self._settings.llm_api_key.get_secret_value()}"
            ),
            "Content-Type": "application/json",
        }
        endpoint = f"{self._settings.llm_base_url.rstrip('/')}/chat/completions"
        max_attempts = self._settings.llm_max_attempts

        for attempt in range(1, max_attempts + 1):
            try:
                response = await self._http_client.post(
                    endpoint,
                    headers=headers,
                    json=request_body,
                )
            except httpx.TimeoutException as exc:
                if attempt < max_attempts:
                    await asyncio.sleep(compute_backoff_seconds(attempt - 1))
                    continue
                raise self._service_error(
                    LLMTimeoutError, "LLM request timed out", attempt, started_at
                ) from exc
            except httpx.ConnectError as exc:
                if attempt < max_attempts:
                    await asyncio.sleep(compute_backoff_seconds(attempt - 1))
                    continue
                raise self._service_error(
                    LLMUpstreamError,
                    "Unable to connect to LLM provider",
                    attempt,
                    started_at,
                ) from exc
            except httpx.HTTPError as exc:
                raise self._service_error(
                    LLMUpstreamError,
                    "LLM provider request failed",
                    attempt,
                    started_at,
                ) from exc

            if response.status_code == 429:
                if attempt < max_attempts:
                    await asyncio.sleep(
                        compute_backoff_seconds(
                            attempt - 1,
                            retry_after=response.headers.get("Retry-After"),
                        )
                    )
                    continue
                raise self._service_error(
                    LLMRateLimitError,
                    "LLM provider rate limit exceeded",
                    attempt,
                    started_at,
                )

            if 500 <= response.status_code < 600:
                if attempt < max_attempts:
                    await asyncio.sleep(compute_backoff_seconds(attempt - 1))
                    continue
                raise self._service_error(
                    LLMUpstreamError,
                    f"LLM provider returned HTTP {response.status_code}",
                    attempt,
                    started_at,
                )

            if response.status_code != 200:
                raise self._service_error(
                    LLMUpstreamError,
                    f"LLM provider rejected request with HTTP {response.status_code}",
                    attempt,
                    started_at,
                )

            return self._parse_response(
                response,
                response_model,
                attempts=attempt,
                started_at=started_at,
            )

        raise RuntimeError("LLM request loop exited without a result")

    @staticmethod
    def _service_error(
        error_type: type[LLMServiceError],
        message: str,
        attempts: int,
        started_at: float,
    ) -> LLMServiceError:
        return error_type(
            message,
            attempts=attempts,
            latency_ms=(time.perf_counter() - started_at) * 1000,
        )

    def _parse_response(
        self,
        response: httpx.Response,
        response_model: type[BaseModel],
        *,
        attempts: int,
        started_at: float,
    ) -> LLMCallResult:
        try:
            payload = response.json()
        except ValueError as exc:
            raise self._service_error(
                LLMSchemaValidationError,
                "LLM provider returned an invalid response",
                attempts,
                started_at,
            ) from exc

        if not isinstance(payload, dict):
            raise self._service_error(
                LLMSchemaValidationError,
                "LLM provider returned an invalid response",
                attempts,
                started_at,
            )

        choices = payload.get("choices")
        if not isinstance(choices, list) or not choices or not isinstance(
            choices[0], dict
        ):
            raise self._service_error(
                LLMSchemaValidationError,
                "LLM provider returned an invalid response",
                attempts,
                started_at,
            )

        message = choices[0].get("message")
        if not isinstance(message, dict) or not isinstance(message.get("content"), str):
            raise self._service_error(
                LLMSchemaValidationError,
                "LLM provider returned an invalid response",
                attempts,
                started_at,
            )

        content = message["content"]
        try:
            response_model.model_validate_json(content)
        except (ValidationError, ValueError) as exc:
            raise self._service_error(
                LLMSchemaValidationError,
                "LLM provider returned invalid structured data",
                attempts,
                started_at,
            ) from exc

        usage = payload.get("usage")
        if not isinstance(usage, dict):
            usage = {}
        model = payload.get("model")
        if not isinstance(model, str):
            model = self._settings.llm_model

        return LLMCallResult(
            content=content,
            model=model,
            prompt_tokens=usage.get("prompt_tokens") or 0,
            completion_tokens=usage.get("completion_tokens") or 0,
            total_tokens=usage.get("total_tokens") or 0,
            latency_ms=(time.perf_counter() - started_at) * 1000,
            attempts=attempts,
        )
