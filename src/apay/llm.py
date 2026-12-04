"""Apertus client: any OpenAI-compatible endpoint (CSCS gateway, or vLLM we start ourselves)."""

from __future__ import annotations

import json
import logging
import re
from functools import lru_cache

from json_repair import repair_json
from openai import BadRequestError, OpenAI

from .config import settings

log = logging.getLogger(__name__)
for _noisy in ("httpx", "httpx2", "openai"):
    logging.getLogger(_noisy).setLevel(logging.WARNING)


def client() -> OpenAI:
    s = settings()
    return _client(s.llm_base_url, s.llm_api_key)


@lru_cache(maxsize=4)
def _client(base_url: str, api_key: str) -> OpenAI:
    return OpenAI(base_url=base_url, api_key=api_key, timeout=180, max_retries=3)


def chat_json(system: str, user: str, schema: dict | None = None, max_tokens: int = 1200) -> dict:
    """One deterministic call (temperature 0, fixed seed) that must return a JSON object.

    Tries guided JSON (vLLM `guided_json`) first; if the server refuses it, falls back to a
    plain call and parses the first {...} block of the answer.
    """
    s = settings()
    messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
    kwargs = {"model": s.llm_name, "messages": messages, "temperature": 0.0,
              "seed": s.llm_seed, "max_tokens": max_tokens}
    try:
        extra = {"guided_json": schema} if schema else None
        resp = client().chat.completions.create(**kwargs, extra_body=extra)
    except BadRequestError as err:  # endpoint without guided decoding
        log.warning("guided decoding refused (%s); retrying without it", err)
        resp = client().chat.completions.create(**kwargs)
    return parse_json(resp.choices[0].message.content or "")


def parse_json(text: str) -> dict:
    """Parse the model's answer; repair near-JSON (missing comma, trailing text) if needed."""
    text = re.sub(r"^```(?:json)?|```$", "", text.strip(), flags=re.MULTILINE)
    match = re.search(r"\{.*\}", text, flags=re.DOTALL)
    if not match:
        return {}
    try:
        return json.loads(match.group(0))
    except json.JSONDecodeError:
        repaired = repair_json(match.group(0), return_objects=True)
        log.warning("repaired malformed JSON from the model")
        return repaired if isinstance(repaired, dict) else {}
