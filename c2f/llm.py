"""One structured call: Gemini 3.7 Flash first, GPT-5.6 Luna as fallback. Every call is metered."""

import base64
import os
import threading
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
# Machines carry the OpenAI key under whichever name their shell already used.
OPENAI_KEYS = ("OPENAI_KEY", "OPEN_AI_API_KEY", "OPENAI_API_KEY")

calls: list[dict] = []  # one record per LLM call: model, label, tokens, seconds
# The assessment fires three calls at once. Building the client lazily without a lock let all
# three build one, and the two that lost the race were garbage collected mid-flight, closing
# their transport: "Cannot send a request, as the client has been closed". Two of the three
# calls then fell back to Luna, which triples the latency (game 8: 25.9 s against 8.8 s for
# the call that survived) and prices goods about twice the expert (docs/bench.md).
_lock = threading.Lock()
_gemini: genai.Client | None = None
_openai: OpenAI | None = None


def gemini_client() -> genai.Client:
    global _gemini
    with _lock:
        if _gemini is None:
            _gemini = genai.Client(api_key=os.environ["GEMINI_API_KEY"])
        return _gemini


def openai_key() -> str:
    return next((os.environ[name] for name in OPENAI_KEYS if os.environ.get(name)), "")


def active_model() -> str:
    """The model a call would actually reach on this machine, for anything that says so up front."""
    return MODEL if os.environ.get("GEMINI_API_KEY") else FALLBACK


def openai_client() -> OpenAI:
    global _openai
    with _lock:
        if _openai is None:
            _openai = OpenAI(api_key=openai_key())
        return _openai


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
    gpt = bool(model and model.startswith("gpt"))
    # Without a Gemini key there is nothing to fall back from, so go to OpenAI straight away
    # rather than burning the first seconds of the minute on a call that cannot be made.
    if gpt or not os.environ.get("GEMINI_API_KEY"):
        model, parsed, usage = _openai_call(
            instructions, text, schema, image_paths, effort, model if gpt else FALLBACK
        )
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
    client = gemini_client()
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
            r = client.models.generate_content(model=model, contents=parts, config=config)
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
    client = openai_client()
    content: list[dict] = [{"type": "input_text", "text": text}]
    for path in image_paths:
        data = base64.b64encode(Path(path).read_bytes()).decode()
        suffix = Path(path).suffix.lstrip(".").lower()
        content.append({"type": "input_image", "image_url": f"data:{MIME[suffix]};base64,{data}"})
    r = client.responses.parse(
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
