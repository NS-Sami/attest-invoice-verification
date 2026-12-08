"""Provider-agnostic structured extraction.

The pipeline calls exactly one function — :func:`extract_structured` — and never
learns which vendor answered. Swapping providers is an env var, not a code
change, which is the whole point: the extraction prompt and the grounding and
validation stages are the durable assets here, and they must outlive whichever
model is currently best at reading invoices.

Retries live here rather than in the SDK so that every provider backs off
identically and the behaviour is unit-testable against a fake clock.
"""

from __future__ import annotations

import base64
import json
import random
import re
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any

from app.config import settings
from app.core.errors import PipelineError, ServiceUnavailableError
from app.core.logging import get_logger

log = get_logger(__name__)

RETRYABLE_STATUS = frozenset({408, 409, 425, 429, 500, 502, 503, 504, 529})


@dataclass(slots=True)
class TokenUsage:
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens,
            "cache_read_tokens": self.cache_read_tokens,
            "cache_write_tokens": self.cache_write_tokens,
            "estimated_cost_usd": round(self.estimated_cost_usd, 6),
        }

    @property
    def estimated_cost_usd(self) -> float:
        return (
            self.input_tokens * settings.LLM_INPUT_COST_PER_MTOK
            + self.output_tokens * settings.LLM_OUTPUT_COST_PER_MTOK
        ) / 1_000_000


@dataclass(slots=True)
class LLMRequest:
    prompt: str
    text_layer: str = ""
    images: list[bytes] = field(default_factory=list)
    model: str = ""
    max_tokens: int = 4096
    json_schema: dict[str, Any] | None = None
    # "classify" | "extract". Stated explicitly rather than inferred from
    # whether a schema is attached — providers that cannot take a schema would
    # otherwise be indistinguishable from a classification call.
    purpose: str = "extract"
    # "low" keeps classification cheap; extraction wants room to reason about
    # layout, which is exactly the sort of thing thinking buys.
    effort: str = "medium"
    thinking: bool = True


@dataclass(slots=True)
class LLMResult:
    text: str
    model: str
    usage: TokenUsage
    latency_ms: int
    provider: str


class RetryableLLMError(Exception):
    """Transient — worth another attempt."""


class FatalLLMError(Exception):
    """A bad request or a refusal. Retrying would produce the same answer."""


class LLMProvider(ABC):
    name: str = "unknown"

    @abstractmethod
    def complete(self, req: LLMRequest) -> LLMResult: ...

    @property
    def supports_structured_output(self) -> bool:
        return False


# ── Anthropic ───────────────────────────────────────────────────────────────


class AnthropicProvider(LLMProvider):
    """Uses the official SDK.

    Structured outputs (``output_config.format``) constrain the response to the
    extraction schema, which removes an entire class of failure — a model that
    prose-wraps its JSON or trails a closing brace. The prompt still demands
    bare JSON so the fallback path stays honest for providers without it.
    """

    name = "anthropic"

    def __init__(self) -> None:
        import anthropic

        self._sdk = anthropic
        self.client = anthropic.Anthropic(
            api_key=settings.LLM_API_KEY or None,
            timeout=float(settings.LLM_TIMEOUT_SECONDS),
            # Retries are owned by this module — see the docstring.
            max_retries=0,
        )

    @property
    def supports_structured_output(self) -> bool:
        return True

    def complete(self, req: LLMRequest) -> LLMResult:
        content: list[dict[str, Any]] = []
        for image in req.images:
            content.append(
                {
                    "type": "image",
                    "source": {
                        "type": "base64",
                        "media_type": "image/png",
                        "data": base64.standard_b64encode(image).decode("ascii"),
                    },
                }
            )
        if req.text_layer:
            content.append(
                {
                    "type": "text",
                    "text": (
                        "Text layer extracted from this document, for reference. "
                        "The page images above are authoritative where the two "
                        "disagree.\n\n<text_layer>\n"
                        f"{req.text_layer}\n</text_layer>"
                    ),
                }
            )
        content.append({"type": "text", "text": "Transcribe this document now."})

        kwargs: dict[str, Any] = {
            "model": req.model,
            "max_tokens": req.max_tokens,
            "system": req.prompt,
            "messages": [{"role": "user", "content": content}],
            "output_config": {"effort": req.effort},
        }
        if not req.thinking:
            kwargs["thinking"] = {"type": "disabled"}
        if req.json_schema is not None:
            kwargs["output_config"]["format"] = {
                "type": "json_schema",
                "schema": req.json_schema,
            }

        started = time.perf_counter()
        try:
            response = self.client.messages.create(**kwargs)
        except self._sdk.RateLimitError as exc:
            raise RetryableLLMError(f"rate limited: {exc}") from exc
        except self._sdk.APIStatusError as exc:
            if exc.status_code in RETRYABLE_STATUS:
                raise RetryableLLMError(f"{exc.status_code}: {exc}") from exc
            raise FatalLLMError(f"{exc.status_code}: {exc}") from exc
        except self._sdk.APIConnectionError as exc:
            raise RetryableLLMError(f"connection error: {exc}") from exc

        latency_ms = int((time.perf_counter() - started) * 1000)

        # A refusal is a real outcome, not an error — the document goes to a
        # human with the reason attached rather than silently failing.
        if response.stop_reason == "refusal":
            raise FatalLLMError("The model declined to process this document.")

        text = "".join(b.text for b in response.content if b.type == "text")
        usage = TokenUsage(
            input_tokens=getattr(response.usage, "input_tokens", 0) or 0,
            output_tokens=getattr(response.usage, "output_tokens", 0) or 0,
            cache_read_tokens=getattr(response.usage, "cache_read_input_tokens", 0) or 0,
            cache_write_tokens=getattr(response.usage, "cache_creation_input_tokens", 0) or 0,
        )
        return LLMResult(
            text=text,
            model=response.model,
            usage=usage,
            latency_ms=latency_ms,
            provider=self.name,
        )


# ── OpenAI ──────────────────────────────────────────────────────────────────


class OpenAIProvider(LLMProvider):
    """Raw HTTP against the Chat Completions API.

    Deliberately not an SDK dependency: this adapter exists so the interface is
    demonstrably provider-agnostic, and one more transitive dependency tree for
    a path most deployments will not take is a poor trade.
    """

    name = "openai"
    BASE_URL = "https://api.openai.com/v1/chat/completions"

    def __init__(self) -> None:
        import httpx

        self._httpx = httpx
        self.client = httpx.Client(timeout=float(settings.LLM_TIMEOUT_SECONDS))

    @property
    def supports_structured_output(self) -> bool:
        return True

    def complete(self, req: LLMRequest) -> LLMResult:
        content: list[dict[str, Any]] = []
        for image in req.images:
            b64 = base64.standard_b64encode(image).decode("ascii")
            content.append(
                {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}"}}
            )
        if req.text_layer:
            content.append(
                {"type": "text", "text": f"<text_layer>\n{req.text_layer}\n</text_layer>"}
            )
        content.append({"type": "text", "text": "Transcribe this document now."})

        payload: dict[str, Any] = {
            "model": req.model,
            "max_completion_tokens": req.max_tokens,
            "messages": [
                {"role": "system", "content": req.prompt},
                {"role": "user", "content": content},
            ],
        }
        if req.json_schema is not None:
            payload["response_format"] = {
                "type": "json_schema",
                "json_schema": {"name": "extraction", "strict": True, "schema": req.json_schema},
            }

        started = time.perf_counter()
        try:
            response = self.client.post(
                self.BASE_URL,
                json=payload,
                headers={"Authorization": f"Bearer {settings.LLM_API_KEY}"},
            )
        except self._httpx.HTTPError as exc:
            raise RetryableLLMError(f"connection error: {exc}") from exc

        if response.status_code in RETRYABLE_STATUS:
            raise RetryableLLMError(f"{response.status_code}: {response.text[:300]}")
        if response.status_code >= 400:
            raise FatalLLMError(f"{response.status_code}: {response.text[:300]}")

        data = response.json()
        usage_raw = data.get("usage") or {}
        return LLMResult(
            text=data["choices"][0]["message"]["content"] or "",
            model=data.get("model", req.model),
            usage=TokenUsage(
                input_tokens=usage_raw.get("prompt_tokens", 0),
                output_tokens=usage_raw.get("completion_tokens", 0),
            ),
            latency_ms=int((time.perf_counter() - started) * 1000),
            provider=self.name,
        )


# ── Gemini ──────────────────────────────────────────────────────────────────


class GeminiProvider(LLMProvider):
    name = "gemini"
    BASE_URL = "https://generativelanguage.googleapis.com/v1beta/models"

    def __init__(self) -> None:
        import httpx

        self._httpx = httpx
        self.client = httpx.Client(timeout=float(settings.LLM_TIMEOUT_SECONDS))

    def complete(self, req: LLMRequest) -> LLMResult:
        parts: list[dict[str, Any]] = []
        for image in req.images:
            parts.append(
                {
                    "inline_data": {
                        "mime_type": "image/png",
                        "data": base64.standard_b64encode(image).decode("ascii"),
                    }
                }
            )
        if req.text_layer:
            parts.append({"text": f"<text_layer>\n{req.text_layer}\n</text_layer>"})
        parts.append({"text": "Transcribe this document now."})

        payload: dict[str, Any] = {
            "systemInstruction": {"parts": [{"text": req.prompt}]},
            "contents": [{"role": "user", "parts": parts}],
            "generationConfig": {
                "maxOutputTokens": req.max_tokens,
                "responseMimeType": "application/json",
            },
        }

        started = time.perf_counter()
        try:
            response = self.client.post(
                f"{self.BASE_URL}/{req.model}:generateContent",
                json=payload,
                headers={"x-goog-api-key": settings.LLM_API_KEY},
            )
        except self._httpx.HTTPError as exc:
            raise RetryableLLMError(f"connection error: {exc}") from exc

        if response.status_code in RETRYABLE_STATUS:
            raise RetryableLLMError(f"{response.status_code}: {response.text[:300]}")
        if response.status_code >= 400:
            raise FatalLLMError(f"{response.status_code}: {response.text[:300]}")

        data = response.json()
        candidates = data.get("candidates") or []
        if not candidates:
            raise FatalLLMError("The model returned no candidates for this document.")
        text = "".join(p.get("text", "") for p in candidates[0]["content"]["parts"])
        usage_raw = data.get("usageMetadata") or {}
        return LLMResult(
            text=text,
            model=req.model,
            usage=TokenUsage(
                input_tokens=usage_raw.get("promptTokenCount", 0),
                output_tokens=usage_raw.get("candidatesTokenCount", 0),
            ),
            latency_ms=int((time.perf_counter() - started) * 1000),
            provider=self.name,
        )


# ── Mock ────────────────────────────────────────────────────────────────────


class MockProvider(LLMProvider):
    """Replays recorded responses from a fixture directory.

    This is what makes the integration tests and the eval harness runnable
    without an API key, and what makes them deterministic — a test that
    sometimes fails because a model phrased something differently teaches
    nobody anything.
    """

    name = "mock"

    def __init__(self, fixture_dir: str | None = None) -> None:
        from pathlib import Path

        self.fixture_dir = Path(
            fixture_dir or settings.LLM_MOCK_FIXTURE_DIR or "app/tests/fixtures"
        )
        self.responses: dict[str, str] = {}
        self.default_response: str | None = None
        self.classification: str = "invoice"
        self.calls: list[LLMRequest] = []
        self.fail_next: Exception | None = None
        self._corpus: list[tuple[list[str], str]] | None = None

    # ── corpus matching ─────────────────────────────────────────────────────

    @staticmethod
    def _corpus_dir():
        """The evaluation dataset, which holds one recorded response per
        document. Resolved from this file so it works from any cwd."""
        from pathlib import Path

        return Path(__file__).resolve().parents[3] / "eval" / "dataset"

    @staticmethod
    def _squash(text: str) -> str:
        return " ".join(str(text).split()).casefold()

    def _corpus_index(self) -> list[tuple[list[str], str]]:
        """Index every recorded response by strings distinctive to its document.

        Without this the mock replays one fixture for every document, which is
        harmless in a test that asserts on that fixture and actively misleading
        anywhere else — `make seed` and the Reprocess button both hand it a real
        document and expect the matching answer back.
        """
        if self._corpus is not None:
            return self._corpus

        corpus: list[tuple[list[str], str]] = []
        directory = self._corpus_dir()
        if directory.is_dir():
            for path in sorted(directory.glob("*.response.json")):
                try:
                    raw = path.read_text(encoding="utf-8")
                    data = json.loads(raw)
                except (OSError, json.JSONDecodeError):  # pragma: no cover
                    continue
                keys = [
                    self._squash(value)
                    for field_name in ("invoice_number", "vendor_name")
                    if (value := (data.get(field_name) or {}).get("value"))
                ]
                if keys:
                    corpus.append((keys, raw))
        self._corpus = corpus
        return corpus

    def _match_document(self, text_layer: str) -> str | None:
        """Find the recorded response whose document this text came from."""
        if not text_layer:
            return None
        haystack = self._squash(text_layer)
        best: tuple[int, str] | None = None
        for keys, raw in self._corpus_index():
            hits = sum(1 for key in keys if key and key in haystack)
            if hits and (best is None or hits > best[0]):
                best = (hits, raw)
        return best[1] if best else None

    def register(self, key: str, response: str | dict[str, Any]) -> None:
        """Reply with ``response`` when ``key`` appears in the document text."""
        self.responses[key] = response if isinstance(response, str) else json.dumps(response)

    def set_default(self, response: str | dict[str, Any]) -> None:
        self.default_response = response if isinstance(response, str) else json.dumps(response)

    def set_classification(self, doc_type: str) -> None:
        self.classification = doc_type

    def complete(self, req: LLMRequest) -> LLMResult:
        self.calls.append(req)

        # Only the extraction call fails: classification swallows its own
        # errors by design, so a test that wants to see a document fail needs
        # the failure to land on the stage that actually stops the pipeline.
        if self.fail_next is not None and req.purpose == "extract":
            error, self.fail_next = self.fail_next, None
            raise error

        if req.purpose == "classify":
            return LLMResult(
                text=self.classification,
                model=req.model or "mock-classify",
                usage=TokenUsage(input_tokens=300, output_tokens=1),
                latency_ms=1,
                provider=self.name,
            )

        body: str | None = None

        # 1. Explicitly registered responses — how tests pin an exact answer.
        for key, value in self.responses.items():
            if key in req.text_layer or key in req.prompt:
                body = value
                break

        # 2. A caller-set default. Takes priority because the eval harness and
        #    several tests deliberately inject a *modified* response for a
        #    document that is also in the corpus, and must get theirs back.
        if body is None:
            body = self.default_response

        # 3. The recorded response for *this* document. This is what makes the
        #    running demo server correct: it has no default set, so reprocessing
        #    a document returns that document's own values instead of whichever
        #    fixture happened to be first on disk.
        if body is None:
            body = self._match_document(req.text_layer)

        if body is None:
            fixture = self.fixture_dir / "extraction.json"
            if fixture.is_file():
                body = fixture.read_text(encoding="utf-8")

        if body is None:
            # Refuse rather than invent. Returning some other document's values
            # would be exactly the silent-wrong-answer failure this whole
            # product exists to prevent.
            body = json.dumps(
                {
                    "unreadable": True,
                    "reason": (
                        "This document is not in the demo corpus. Set "
                        "LLM_PROVIDER=anthropic and an API key to read new documents."
                    ),
                    "line_items": [],
                }
            )

        return LLMResult(
            text=body,
            model=req.model or "mock",
            usage=TokenUsage(input_tokens=1200, output_tokens=400),
            latency_ms=1,
            provider=self.name,
        )


# ── Client ──────────────────────────────────────────────────────────────────

_PROVIDERS: dict[str, type[LLMProvider]] = {
    "anthropic": AnthropicProvider,
    "openai": OpenAIProvider,
    "gemini": GeminiProvider,
    "mock": MockProvider,
}


@lru_cache(maxsize=1)
def get_provider() -> LLMProvider:
    try:
        return _PROVIDERS[settings.LLM_PROVIDER]()
    except KeyError as exc:  # pragma: no cover — pydantic validates the literal
        raise ServiceUnavailableError(f"Unknown LLM provider: {settings.LLM_PROVIDER}") from exc
    except ImportError as exc:
        raise ServiceUnavailableError(
            f"The {settings.LLM_PROVIDER} client library is not installed."
        ) from exc


def reset_provider() -> None:
    """Test hook."""
    get_provider.cache_clear()


def _sleep_for(attempt: int) -> float:
    """Exponential backoff with full jitter.

    Full jitter rather than a fixed multiplier: when a batch of documents hits a
    rate limit together, synchronised retries just reproduce the same spike.
    """
    ceiling = min(2.0**attempt, 30.0)
    return random.uniform(0, ceiling)


def call_with_retry(req: LLMRequest, *, provider: LLMProvider | None = None) -> LLMResult:
    client = provider or get_provider()
    last_error: Exception | None = None

    for attempt in range(settings.LLM_MAX_RETRIES):
        try:
            return client.complete(req)
        except RetryableLLMError as exc:
            last_error = exc
            if attempt == settings.LLM_MAX_RETRIES - 1:
                break
            delay = _sleep_for(attempt)
            log.warning(
                "llm_retry",
                provider=client.name,
                attempt=attempt + 1,
                delay_s=round(delay, 2),
                error=str(exc),
            )
            time.sleep(delay)
        except FatalLLMError as exc:
            log.error("llm_fatal", provider=client.name, error=str(exc))
            raise PipelineError(str(exc)) from exc

    raise PipelineError(
        f"The extraction service did not respond after {settings.LLM_MAX_RETRIES} attempts. "
        f"Last error: {last_error}"
    )


_FENCE = re.compile(r"```(?:json)?\s*(.*?)\s*```", re.S)


def parse_json_response(text: str) -> dict[str, Any]:
    """Recover a JSON object from a model response.

    Structured-output mode makes this a no-op, but the fallback path is real for
    providers without it, and a response that is 99% correct JSON wrapped in an
    apology should not cost a document a full reprocess.
    """
    candidate = text.strip()
    if not candidate:
        raise ValueError("The model returned an empty response.")

    if match := _FENCE.search(candidate):
        candidate = match.group(1).strip()

    try:
        parsed = json.loads(candidate)
    except json.JSONDecodeError:
        # Fall back to the outermost balanced object in the response.
        start, depth, in_string, escaped = candidate.find("{"), 0, False, False
        if start == -1:
            raise ValueError("The model's response contained no JSON object.") from None
        for i in range(start, len(candidate)):
            ch = candidate[i]
            if escaped:
                escaped = False
                continue
            if ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = not in_string
            elif not in_string:
                if ch == "{":
                    depth += 1
                elif ch == "}":
                    depth -= 1
                    if depth == 0:
                        parsed = json.loads(candidate[start : i + 1])
                        break
        else:
            raise ValueError("The model's response contained no complete JSON object.") from None

    if not isinstance(parsed, dict):
        raise ValueError("The model returned JSON, but not an object.")
    return parsed


def extract_structured(
    image_bytes: list[bytes],
    text_layer: str,
    schema: dict[str, Any] | None,
    prompt: str,
    *,
    model: str | None = None,
    max_tokens: int | None = None,
    effort: str = "medium",
    thinking: bool = True,
) -> tuple[dict[str, Any], LLMResult]:
    """The pipeline's single entry point into any model.

    Returns the parsed object alongside the raw result, because the raw response
    and its token usage are persisted verbatim on the extraction row — a value
    you cannot trace back to the response that produced it is not auditable.
    """
    client = get_provider()
    req = LLMRequest(
        prompt=prompt,
        text_layer=text_layer,
        images=image_bytes,
        model=model or settings.LLM_EXTRACTION_MODEL,
        max_tokens=max_tokens or settings.LLM_MAX_OUTPUT_TOKENS,
        json_schema=schema if client.supports_structured_output else None,
        effort=effort,
        thinking=thinking,
        purpose="extract",
    )
    result = call_with_retry(req, provider=client)
    return parse_json_response(result.text), result


def complete_text(
    prompt: str,
    *,
    image_bytes: list[bytes] | None = None,
    text_layer: str = "",
    model: str | None = None,
    max_tokens: int = 16,
    effort: str = "low",
    thinking: bool = False,
) -> LLMResult:
    """For the classify stage, which wants one token and no reasoning."""
    return call_with_retry(
        LLMRequest(
            prompt=prompt,
            text_layer=text_layer,
            images=image_bytes or [],
            model=model or settings.LLM_CLASSIFY_MODEL,
            max_tokens=max_tokens,
            json_schema=None,
            effort=effort,
            thinking=thinking,
            purpose="classify",
        )
    )
