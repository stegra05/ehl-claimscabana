"""One structured call: Gemini 3.7 Flash first, GPT-5.6 Luna as fallback. Every call is metered."""

import base64
import os
import time
from pathlib import Path

from dotenv import load_dotenv
from google import genai
from google.genai import errors, types
from openai import OpenAI
from pydantic import BaseModel

load_dotenv()
MODEL = os.environ.get("C2F_MODEL", "gemini-3.7-flash")
FALLBACK = os.environ.get("C2F_FALLBACK_MODEL", "gpt-5.6-luna")
MIME = {"png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg", "webp": "image/webp"}
GEMINI_TRIES = 4  # paid tier now; retry 503s briefly before falling back to Luna

calls: list[dict] = []  # one record per LLM call: model, label, tokens, seconds
_gemini: genai.Client | None = None
_openai: OpenAI | None = None


def structured[T: BaseModel](
    instructions: str,
    text: str,
    schema: type[T],
    image_paths: list[str] = (),
    effort: str = "low",
    label: str = "",
    model: str | None = None,
) -> T:
    """model overrides the default; a gpt-* name goes to OpenAI directly, else Gemini."""
    t0 = time.perf_counter()
    if model and model.startswith("gpt"):
        model, parsed, usage = _openai_call(instructions, text, schema, image_paths, effort, model)
    else:
        try:
            model, parsed, usage = _gemini_call(
                instructions, text, schema, image_paths, effort, model or MODEL
            )
        except Exception as e:
            print(f"{model or MODEL} failed ({str(e)[:80]}), falling back to {FALLBACK}")
            model, parsed, usage = _openai_call(instructions, text, schema, image_paths, effort)
    calls.append(
        {
            "label": label or schema.__name__,
            "model": model,
            "effort": effort,
            "images": len(image_paths),
            **usage,
            "seconds": round(time.perf_counter() - t0, 2),
        }
    )
    return parsed


def _gemini_call(instructions, text, schema, image_paths, effort, model=MODEL):
    global _gemini
    if _gemini is None:
        _gemini = genai.Client(api_key=os.environ["GEMINI_API_KEY"])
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
    for i in range(GEMINI_TRIES):
        try:
            r = _gemini.models.generate_content(model=model, contents=parts, config=config)
            break
        except errors.APIError as e:
            if e.code not in (429, 503) or i == GEMINI_TRIES - 1:
                raise
            time.sleep(0.5)
    u = r.usage_metadata
    parsed = r.parsed if isinstance(r.parsed, schema) else schema.model_validate(r.parsed)
    return (
        model,
        parsed,
        {
            "input_tokens": u.prompt_token_count,
            "cached_tokens": u.cached_content_token_count,
            "output_tokens": u.candidates_token_count,
            "reasoning_tokens": u.thoughts_token_count,
        },
    )


def _openai_call(instructions, text, schema, image_paths, effort, model=FALLBACK):
    global _openai
    if _openai is None:
        _openai = OpenAI(api_key=os.environ["OPENAI_KEY"])
    content: list[dict] = [{"type": "input_text", "text": text}]
    for path in image_paths:
        data = base64.b64encode(Path(path).read_bytes()).decode()
        suffix = Path(path).suffix.lstrip(".").lower()
        content.append({"type": "input_image", "image_url": f"data:{MIME[suffix]};base64,{data}"})
    r = _openai.responses.parse(
        model=model,
        instructions=instructions,
        input=[{"role": "user", "content": content}],
        text_format=schema,
        reasoning={"effort": effort},
    )
    if r.output_parsed is None:
        raise RuntimeError(f"no parsed output: {r.output_text[:300]}")
    u = r.usage
    return (
        model,
        r.output_parsed,
        {
            "input_tokens": u.input_tokens,
            "cached_tokens": u.input_tokens_details.cached_tokens,
            "output_tokens": u.output_tokens,
            "reasoning_tokens": u.output_tokens_details.reasoning_tokens,
        },
    )


def drain_calls() -> list[dict]:
    """Return and clear the call records gathered since the last drain."""
    out, calls[:] = list(calls), []
    return out
