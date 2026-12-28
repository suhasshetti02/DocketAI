import asyncio
import json
import math
import os
import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

from app.provider_policy import cloud_authorized, provider_attempt

BACKEND_DIR = Path(__file__).resolve().parents[2]
if os.getenv("DOCKET_DISABLE_DOTENV") != "1":
    load_dotenv(BACKEND_DIR / ".env", override=False)

DEFAULT_GEMINI_MODEL = "gemini-4-hydrogen"


_PLACEHOLDER_API_KEYS = frozenset({
    "replace_me",
    "your_gemini_api_key_here",
    "your_api_key_here",
    "changeme",
    "none",
    "null",
})


def is_gemini_enabled() -> bool:
    return cloud_authorized() and has_gemini_key()


def has_gemini_key() -> bool:
    api_key = (os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY") or "").strip()
    if len(api_key) < 10:
        return False
    return api_key.lower() not in _PLACEHOLDER_API_KEYS


def _clean_json_text(raw_text: str) -> str:
    text = raw_text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.IGNORECASE)
        text = re.sub(r"\s*```$", "", text)
    return text.strip()


def _extract_response_text(response: Any) -> str | None:
    text = getattr(response, "text", None)
    if text:
        return str(text).strip()

    candidates = getattr(response, "candidates", None)
    if candidates:
        content = getattr(candidates[0], "content", None)
        if content:
            parts = getattr(content, "parts", None)
            if parts:
                joined = "".join(
                    str(getattr(part, "text", ""))
                    for part in parts
                    if getattr(part, "text", None)
                ).strip()
                if joined:
                    return joined
    return None


def _parse_json_response(raw: str | None) -> dict[str, Any] | None:
    if not raw:
        return None
    cleaned = _clean_json_text(raw)
    try:
        parsed = json.loads(cleaned)
        return parsed if isinstance(parsed, dict) else None
    except Exception:
        match = re.search(r"\{.*\}", cleaned, flags=re.DOTALL)
        if not match:
            return None
        try:
            return json.loads(match.group(0))
        except Exception:
            return None


def _resolve_timeout(timeout_seconds: float | None) -> float | None:
    try:
        effective = (
            timeout_seconds
            if timeout_seconds is not None
            else float(os.getenv("GEMINI_TIMEOUT_SECONDS", "15"))
        )
    except (TypeError, ValueError):
        return None
    if not math.isfinite(effective) or effective <= 0:
        return None
    return min(effective, 60.0)


def generate_text(
    prompt: str,
    *,
    system_prompt: str | None = None,
    model: str | None = None,
    timeout_seconds: float | None = None,
) -> str | None:
    if not is_gemini_enabled():
        return None

    effective_timeout = _resolve_timeout(timeout_seconds)
    if effective_timeout is None:
        return None

    try:
        from google import genai
        from google.genai import types
    except Exception:
        return None

    api_key = (os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY") or "").strip()
    if not api_key:
        return None

    try:
        client = genai.Client(api_key=api_key)
        model_name = model or os.getenv("GEMINI_MODEL", DEFAULT_GEMINI_MODEL)
        config = types.GenerateContentConfig(system_instruction=system_prompt)
    except Exception:
        return None

    def _call_model() -> str | None:
        response = client.models.generate_content(
            model=model_name,
            contents=prompt,
            config=config,
        )
        return _extract_response_text(response)

    provider_attempt()
    executor = ThreadPoolExecutor(max_workers=1)
    future = executor.submit(_call_model)
    try:
        return future.result(timeout=effective_timeout)
    except TimeoutError:
        future.cancel()
        return None
    except Exception:
        return None
    finally:
        # Never block on shutdown(wait=True) if an external SDK HTTP call stalls past timeout.
        executor.shutdown(wait=False, cancel_futures=True)


def generate_json(
    prompt: str,
    *,
    system_prompt: str | None = None,
    model: str | None = None,
    timeout_seconds: float | None = None,
) -> dict[str, Any] | None:
    raw = generate_text(
        prompt,
        system_prompt=system_prompt,
        model=model,
        timeout_seconds=timeout_seconds,
    )
    return _parse_json_response(raw)


async def agenerate_json(
    prompt: str,
    *,
    system_prompt: str | None = None,
    model: str | None = None,
    response_schema: Any = None,
    timeout_seconds: float | None = None,
) -> dict[str, Any] | None:
    """Async structured JSON generation via google-genai aio client with bounded timeout."""
    if not is_gemini_enabled():
        return None

    effective_timeout = _resolve_timeout(timeout_seconds)
    if effective_timeout is None:
        return None

    try:
        from google import genai
        from google.genai import types
    except Exception:
        return None

    api_key = (os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY") or "").strip()
    if not api_key:
        return None

    try:
        client = genai.Client(api_key=api_key)
        model_name = model or os.getenv("GEMINI_MODEL", DEFAULT_GEMINI_MODEL)
        cfg_kwargs: dict[str, Any] = {
            "system_instruction": system_prompt,
            "response_mime_type": "application/json",
        }
        if response_schema is not None:
            cfg_kwargs["response_schema"] = response_schema
        config = types.GenerateContentConfig(**cfg_kwargs)
        provider_attempt()
        response = await asyncio.wait_for(
            client.aio.models.generate_content(
                model=model_name,
                contents=prompt,
                config=config,
            ),
            timeout=effective_timeout,
        )
        return _parse_json_response(_extract_response_text(response))
    except Exception:
        return None
