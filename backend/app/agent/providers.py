"""Real Groq (primary) & Gemini (configurable fallback) tool-calling LLM adapters.

Zero mock/fabricated responses: if neither provider key is configured or both fail,
raises ProviderUnavailableError honestly.
"""

import asyncio
import contextlib
import json
import time
import uuid
from typing import Any, Protocol

import httpx

from app.agent.types import (
    LLMMessage,
    LLMResponse,
    LLMUsage,
    ProviderUnavailableError,
    ToolCallProposal,
    ToolDefinition,
)
from app.core.config import Settings


class LLMProvider(Protocol):
    """Protocol implemented by real providers and clearly labeled unit-test doubles."""

    name: str
    model: str

    async def complete(
        self,
        *,
        messages: list[LLMMessage],
        tools: list[ToolDefinition],
        temperature: float = 0.2,
    ) -> LLMResponse: ...


def _estimate_cost_usd(
    *,
    prompt_tokens: int,
    completion_tokens: int,
    input_per_1m: float,
    output_per_1m: float,
) -> float:
    return round(
        (prompt_tokens / 1_000_000.0) * input_per_1m
        + (completion_tokens / 1_000_000.0) * output_per_1m,
        6,
    )


def _has_real_key(key: str | None) -> bool:
    if not key or len(key.strip()) < 10:
        return False
    low = key.lower()
    return not any(m in low for m in ("your_", "replace_with", "change_me", "placeholder"))


class GroqProvider:
    """Groq OpenAI-compatible Chat Completions adapter with native tool calling."""

    def __init__(self, settings: Settings) -> None:
        self.name = "groq"
        self.model = settings.groq_model
        self._api_key = settings.groq_api_key or ""
        self._base_url = settings.groq_base_url.rstrip("/")
        self._timeout = settings.llm_timeout_seconds
        self._max_retries = settings.llm_max_retries
        self._in_price = settings.groq_input_price_per_1m_usd
        self._out_price = settings.groq_output_price_per_1m_usd

    @property
    def configured(self) -> bool:
        return _has_real_key(self._api_key)

    async def complete(
        self,
        *,
        messages: list[LLMMessage],
        tools: list[ToolDefinition],
        temperature: float = 0.2,
    ) -> LLMResponse:
        if not self.configured:
            raise ProviderUnavailableError("GROQ_API_KEY is not configured.")

        api_messages: list[dict[str, Any]] = []
        for m in messages:
            if m.role == "tool":
                api_messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": m.tool_call_id or "call_0",
                        "content": m.content,
                    }
                )
            elif m.role == "assistant" and m.tool_calls:
                api_messages.append(
                    {
                        "role": "assistant",
                        "content": m.content or None,
                        "tool_calls": [
                            {
                                "id": tc.call_id,
                                "type": "function",
                                "function": {
                                    "name": tc.name,
                                    "arguments": json.dumps(tc.arguments),
                                },
                            }
                            for tc in m.tool_calls
                        ],
                    }
                )
            else:
                api_messages.append({"role": m.role, "content": m.content})

        body: dict[str, Any] = {
            "model": self.model,
            "messages": api_messages,
            "temperature": temperature,
            "max_completion_tokens": 1536,
        }
        if self.model.startswith("openai/gpt-oss"):
            # Keep reasoning compact so tool-calling never truncates & fits 8k TPM windows.
            body["reasoning_effort"] = "low"
        if tools:
            body["tools"] = [
                {
                    "type": "function",
                    "function": {
                        "name": t.name,
                        "description": t.description,
                        "parameters": t.parameters,
                    },
                }
                for t in tools
            ]
            body["tool_choice"] = "auto"

        headers = {"Authorization": f"Bearer {self._api_key}", "Content-Type": "application/json"}
        url = f"{self._base_url}/chat/completions"

        last_err: Exception | None = None
        for attempt in range(self._max_retries + 1):
            t0 = time.perf_counter()
            try:
                async with httpx.AsyncClient(timeout=self._timeout) as client:
                    resp = await client.post(url, headers=headers, json=body)
                latency_ms = int((time.perf_counter() - t0) * 1000)

                if resp.status_code in (429, 500, 502, 503, 504) and attempt < self._max_retries:
                    retry_after = resp.headers.get("retry-after")
                    wait_s = 2.0 * (2**attempt)
                    if retry_after:
                        with contextlib.suppress(ValueError):
                            wait_s = min(18.0, max(1.0, float(retry_after)))
                    await asyncio.sleep(wait_s)
                    continue
                if resp.status_code == 400 and attempt < self._max_retries:
                    err_code = None
                    try:
                        err_code = (resp.json().get("error") or {}).get("code")
                    except (ValueError, AttributeError):
                        err_code = None
                    if err_code == "tool_use_failed":
                        body["temperature"] = 0.0
                        await asyncio.sleep(0.5)
                        continue
                if resp.status_code >= 400:
                    err_code = None
                    try:
                        err_code = (resp.json().get("error") or {}).get("code")
                    except (ValueError, AttributeError):
                        err_code = None
                    raise ProviderUnavailableError(
                        f"Groq returned HTTP {resp.status_code}.",
                        details={"status_code": resp.status_code, "error_code": err_code},
                    )

                data = resp.json()
                choice = data["choices"][0]
                msg = choice["message"]
                calls: list[ToolCallProposal] = []
                for raw_tc in msg.get("tool_calls") or []:
                    fn = raw_tc.get("function", {})
                    raw_args = fn.get("arguments", "{}")
                    try:
                        parsed_args = (
                            json.loads(raw_args) if isinstance(raw_args, str) else dict(raw_args)
                        )
                        if not isinstance(parsed_args, dict):
                            parsed_args = {}
                    except (json.JSONDecodeError, TypeError, ValueError):
                        parsed_args = {}
                    calls.append(
                        ToolCallProposal(
                            call_id=raw_tc.get("id") or f"call_{uuid.uuid4().hex[:8]}",
                            name=str(fn.get("name", "")),
                            arguments=parsed_args,
                        )
                    )

                usage_raw = data.get("usage") or {}
                pt = int(usage_raw.get("prompt_tokens") or 0)
                ct = int(usage_raw.get("completion_tokens") or 0)
                cost = _estimate_cost_usd(
                    prompt_tokens=pt,
                    completion_tokens=ct,
                    input_per_1m=self._in_price,
                    output_per_1m=self._out_price,
                )
                return LLMResponse(
                    text=str(msg.get("content") or ""),
                    tool_calls=calls,
                    usage=LLMUsage(
                        provider=self.name,
                        model=self.model,
                        prompt_tokens=pt,
                        completion_tokens=ct,
                        estimated_cost_usd=cost,
                        latency_ms=latency_ms,
                    ),
                    finish_reason=str(choice.get("finish_reason") or "stop"),
                )
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                last_err = exc
                if attempt < self._max_retries:
                    await asyncio.sleep(0.5 * (2**attempt))
                    continue
                raise ProviderUnavailableError(
                    f"Groq request failed ({type(exc).__name__})."
                ) from exc

        raise ProviderUnavailableError(
            f"Groq exhausted retries ({type(last_err).__name__ if last_err else 'unknown'})."
        )


def _strip_unsupported_gemini_schema_keys(schema: Any) -> Any:
    """Recursively keep JSON Schema fields accepted by Gemini functionDeclarations."""
    if isinstance(schema, list):
        return [_strip_unsupported_gemini_schema_keys(item) for item in schema]
    if not isinstance(schema, dict):
        return schema
    allowed = {
        "type",
        "description",
        "enum",
        "items",
        "properties",
        "required",
        "anyOf",
        "minimum",
        "maximum",
        "minLength",
        "maxLength",
    }
    cleaned: dict[str, Any] = {}
    for k, v in schema.items():
        if k in allowed:
            if k == "properties" and isinstance(v, dict):
                cleaned[k] = {pk: _strip_unsupported_gemini_schema_keys(pv) for pk, pv in v.items()}
            else:
                cleaned[k] = _strip_unsupported_gemini_schema_keys(v)
    return cleaned


class GeminiProvider:
    """Gemini REST generateContent adapter with native function calling."""

    def __init__(self, settings: Settings) -> None:
        self.name = "gemini"
        self.model = settings.gemini_model
        self._api_key = settings.gemini_api_key or ""
        self._base_url = settings.gemini_base_url.rstrip("/")
        self._timeout = settings.llm_timeout_seconds
        self._max_retries = settings.llm_max_retries
        self._in_price = settings.gemini_input_price_per_1m_usd
        self._out_price = settings.gemini_output_price_per_1m_usd

    @property
    def configured(self) -> bool:
        return _has_real_key(self._api_key)

    async def complete(
        self,
        *,
        messages: list[LLMMessage],
        tools: list[ToolDefinition],
        temperature: float = 0.2,
    ) -> LLMResponse:
        if not self.configured:
            raise ProviderUnavailableError("GEMINI_API_KEY is not configured.")

        system_texts: list[str] = []
        contents: list[dict[str, Any]] = []
        for m in messages:
            if m.role == "system":
                system_texts.append(m.content)
            elif m.role == "user":
                contents.append({"role": "user", "parts": [{"text": m.content}]})
            elif m.role == "assistant":
                parts: list[dict[str, Any]] = []
                if m.content:
                    parts.append({"text": m.content})
                for tc in m.tool_calls:
                    parts.append({"functionCall": {"name": tc.name, "args": tc.arguments}})
                if parts:
                    contents.append({"role": "model", "parts": parts})
            elif m.role == "tool":
                try:
                    parsed_resp = json.loads(m.content)
                    if not isinstance(parsed_resp, dict):
                        parsed_resp = {"result": parsed_resp}
                except (json.JSONDecodeError, TypeError, ValueError):
                    parsed_resp = {"result": m.content}
                contents.append(
                    {
                        "role": "user",
                        "parts": [
                            {
                                "functionResponse": {
                                    "name": m.tool_name or "tool",
                                    "response": parsed_resp,
                                }
                            }
                        ],
                    }
                )

        body: dict[str, Any] = {
            "contents": contents,
            "generationConfig": {"temperature": temperature},
        }
        if system_texts:
            body["systemInstruction"] = {"parts": [{"text": "\n\n".join(system_texts)}]}
        if tools:
            body["tools"] = [
                {
                    "functionDeclarations": [
                        {
                            "name": t.name,
                            "description": t.description,
                            "parameters": _strip_unsupported_gemini_schema_keys(t.parameters),
                        }
                        for t in tools
                    ]
                }
            ]

        url = f"{self._base_url}/models/{self.model}:generateContent"
        headers = {"x-goog-api-key": self._api_key, "Content-Type": "application/json"}

        last_err: Exception | None = None
        for attempt in range(self._max_retries + 1):
            t0 = time.perf_counter()
            try:
                async with httpx.AsyncClient(timeout=self._timeout) as client:
                    resp = await client.post(url, headers=headers, json=body)
                latency_ms = int((time.perf_counter() - t0) * 1000)

                if resp.status_code in (429, 500, 502, 503, 504) and attempt < self._max_retries:
                    retry_after = resp.headers.get("retry-after")
                    wait_s = 2.0 * (2**attempt)
                    if retry_after:
                        with contextlib.suppress(ValueError):
                            wait_s = min(18.0, max(1.0, float(retry_after)))
                    await asyncio.sleep(wait_s)
                    continue
                if resp.status_code >= 400:
                    raise ProviderUnavailableError(
                        f"Gemini returned HTTP {resp.status_code}.",
                        details={"status_code": resp.status_code},
                    )

                data = resp.json()
                cands = data.get("candidates") or []
                parts_out = cands[0].get("content", {}).get("parts", []) if cands else []
                text_chunks: list[str] = []
                calls: list[ToolCallProposal] = []
                for part in parts_out:
                    if "text" in part:
                        text_chunks.append(str(part["text"]))
                    if "functionCall" in part:
                        fc = part["functionCall"]
                        raw_args = fc.get("args") or {}
                        calls.append(
                            ToolCallProposal(
                                call_id=f"gcall_{uuid.uuid4().hex[:8]}",
                                name=str(fc.get("name", "")),
                                arguments=dict(raw_args) if isinstance(raw_args, dict) else {},
                            )
                        )

                um = data.get("usageMetadata") or {}
                pt = int(um.get("promptTokenCount") or 0)
                ct = int(um.get("candidatesTokenCount") or 0)
                cost = _estimate_cost_usd(
                    prompt_tokens=pt,
                    completion_tokens=ct,
                    input_per_1m=self._in_price,
                    output_per_1m=self._out_price,
                )
                return LLMResponse(
                    text="\n".join(text_chunks).strip(),
                    tool_calls=calls,
                    usage=LLMUsage(
                        provider=self.name,
                        model=self.model,
                        prompt_tokens=pt,
                        completion_tokens=ct,
                        estimated_cost_usd=cost,
                        latency_ms=latency_ms,
                    ),
                    finish_reason=str(cands[0].get("finishReason", "STOP")) if cands else "STOP",
                )
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                last_err = exc
                if attempt < self._max_retries:
                    await asyncio.sleep(0.5 * (2**attempt))
                    continue
                raise ProviderUnavailableError(
                    f"Gemini request failed ({type(exc).__name__})."
                ) from exc

        raise ProviderUnavailableError(
            f"Gemini exhausted retries ({type(last_err).__name__ if last_err else 'unknown'})."
        )


class FallbackLLMRouter:
    """Tries configured default provider (Groq) and falls back cleanly to Gemini."""

    def __init__(self, settings: Settings) -> None:
        groq = GroqProvider(settings)
        gemini = GeminiProvider(settings)
        if settings.default_llm_provider == "gemini":
            self._providers: list[GroqProvider | GeminiProvider] = [gemini, groq]
        else:
            self._providers = [groq, gemini]
        self.name = self._providers[0].name
        self.model = self._providers[0].model

    def available_providers(self) -> list[str]:
        return [p.name for p in self._providers if p.configured]

    async def complete(
        self,
        *,
        messages: list[LLMMessage],
        tools: list[ToolDefinition],
        temperature: float = 0.2,
    ) -> LLMResponse:
        errors: list[str] = []
        for provider in self._providers:
            if not provider.configured:
                errors.append(f"{provider.name}: API key not configured")
                continue
            try:
                return await provider.complete(
                    messages=messages, tools=tools, temperature=temperature
                )
            except ProviderUnavailableError as exc:
                errors.append(f"{provider.name}: {exc.message}")
        raise ProviderUnavailableError(
            "No live LLM provider is currently available. "
            "Configure GROQ_API_KEY (default) or GEMINI_API_KEY (fallback).",
            details={"provider_errors": errors},
        )
