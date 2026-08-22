"""One structured call to OpenAI. Model and key from the environment. Every call is metered."""

import base64
import os
import time
from pathlib import Path

from dotenv import load_dotenv
from openai import OpenAI
from pydantic import BaseModel

load_dotenv()
MODEL = os.environ.get("C2F_MODEL", "gpt-5.6-luna")

_client: OpenAI | None = None
calls: list[dict] = []  # one record per LLM call: model, label, tokens, seconds


def client() -> OpenAI:
    global _client
    if _client is None:
        _client = OpenAI(api_key=os.environ["OPENAI_KEY"])
    return _client


def structured[T: BaseModel](
    instructions: str,
    text: str,
    schema: type[T],
    image_paths: list[str] = (),
    effort: str = "low",
    label: str = "",
) -> T:
    content: list[dict] = [{"type": "input_text", "text": text}]
    for path in image_paths:
        data = base64.b64encode(Path(path).read_bytes()).decode()
        suffix = Path(path).suffix.lstrip(".").replace("jpg", "jpeg")
        content.append({"type": "input_image", "image_url": f"data:image/{suffix};base64,{data}"})
    t0 = time.perf_counter()
    response = client().responses.parse(
        model=MODEL,
        instructions=instructions,
        input=[{"role": "user", "content": content}],
        text_format=schema,
        reasoning={"effort": effort},
    )
    usage = response.usage
    calls.append(
        {
            "label": label or schema.__name__,
            "model": MODEL,
            "effort": effort,
            "images": len(image_paths),
            "input_tokens": usage.input_tokens if usage else None,
            "cached_tokens": usage.input_tokens_details.cached_tokens if usage else None,
            "output_tokens": usage.output_tokens if usage else None,
            "reasoning_tokens": usage.output_tokens_details.reasoning_tokens if usage else None,
            "seconds": round(time.perf_counter() - t0, 2),
        }
    )
    if response.output_parsed is None:
        raise RuntimeError(f"no parsed output: {response.output_text[:500]}")
    return response.output_parsed


def drain_calls() -> list[dict]:
    """Return and clear the call records gathered since the last drain."""
    out, calls[:] = list(calls), []
    return out
