"""One structured call to Gemini. Model and key from the environment. Every call is metered."""

import os
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from dotenv import load_dotenv
from google import genai
from google.genai import errors, types
from pydantic import BaseModel

load_dotenv()
MODEL = os.environ.get("C2F_MODEL", "gemini-3.7-flash")
FALLBACK_MODEL = os.environ.get("C2F_FALLBACK_MODEL", "gemini-3.6-flash")
# Both models are called concurrently; the first successful answer wins. Gemini 3.7 returns
# 503 under load, and the one-minute window leaves no room for sequential retries.
RACE = [MODEL, FALLBACK_MODEL]
MIME = {"png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg", "webp": "image/webp"}

_client: genai.Client | None = None
calls: list[dict] = []  # one record per LLM call: model, label, tokens, seconds


def client() -> genai.Client:
    global _client
    if _client is None:
        _client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])
    return _client


def structured[T: BaseModel](
    instructions: str,
    text: str,
    schema: type[T],
    image_paths: list[str] = (),
    effort: str = "high",
    label: str = "",
) -> T:
    parts: list = [text]
    for path in image_paths:
        suffix = Path(path).suffix.lstrip(".").lower()
        parts.append(types.Part.from_bytes(data=Path(path).read_bytes(), mime_type=MIME[suffix]))
    config = types.GenerateContentConfig(
        system_instruction=instructions,
        response_mime_type="application/json",
        response_schema=schema,
        thinking_config=types.ThinkingConfig(thinking_level=effort.upper()),
        temperature=0.2,
    )
    t0 = time.perf_counter()
    model, response = _race(parts, config)
    u = response.usage_metadata
    calls.append(
        {
            "label": label or schema.__name__,
            "model": model,
            "effort": effort,
            "images": len(image_paths),
            "input_tokens": u.prompt_token_count if u else None,
            "cached_tokens": u.cached_content_token_count if u else None,
            "output_tokens": u.candidates_token_count if u else None,
            "reasoning_tokens": u.thoughts_token_count if u else None,
            "seconds": round(time.perf_counter() - t0, 2),
        }
    )
    parsed = response.parsed
    if parsed is None:
        raise RuntimeError(f"no parsed output: {response.text[:500]}")
    return parsed if isinstance(parsed, schema) else schema.model_validate(parsed)


def _race(parts: list, config: types.GenerateContentConfig) -> tuple[str, object]:
    def call(model: str):
        for _ in range(2):
            try:
                return model, client().models.generate_content(
                    model=model, contents=parts, config=config
                )
            except errors.APIError as e:
                if e.code not in (429, 503):
                    raise
                print(f"{model}: {e.code}")
                time.sleep(0.5)
        raise RuntimeError(f"{model}: unavailable")

    with ThreadPoolExecutor(len(RACE)) as pool:
        futures = [pool.submit(call, m) for m in RACE]
        last: Exception | None = None
        for f in as_completed(futures):
            try:
                return f.result()
            except Exception as e:
                last = e
        raise RuntimeError(f"all models failed: {last!r}")


def drain_calls() -> list[dict]:
    """Return and clear the call records gathered since the last drain."""
    out, calls[:] = list(calls), []
    return out
