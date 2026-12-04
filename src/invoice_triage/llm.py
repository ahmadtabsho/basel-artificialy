"""The Apertus client: OpenAI-compatible gateway, temperature 0, every response cached on disk.

The cache makes a rerun reproducible and free: a request already answered is read back, keyed by
the hash of the whole request (model, messages, schema, parameters).
"""

import hashlib
import json
import logging
import threading
import time
from typing import Any

from openai import APIError, OpenAI

from .config import CACHE_DIR, LLM_API_KEY, LLM_BASE_URL, LLM_NAME, RANDOM_SEED

logger = logging.getLogger(__name__)

MAX_ATTEMPTS = 4


class ApertusClient:
    def __init__(self, model: str = LLM_NAME, cache_dir=CACHE_DIR / "llm") -> None:
        if not LLM_API_KEY:
            raise RuntimeError("LLM_API_KEY is not set: copy .env.example to .env and fill it in.")
        self.model = model
        self._client = OpenAI(base_url=LLM_BASE_URL, api_key=LLM_API_KEY, timeout=300)
        self._cache_dir = cache_dir
        self._cache_dir.mkdir(parents=True, exist_ok=True)

    def chat(
        self,
        messages: list[dict[str, Any]],
        *,
        json_schema: dict[str, Any] | None = None,
        max_tokens: int = 2048,
        **parameters: Any,
    ) -> dict[str, Any]:
        """One chat completion, as the gateway returns it (a dict), from the cache if known."""
        request: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "temperature": 0,
            "seed": RANDOM_SEED,
            "max_tokens": max_tokens,
            **parameters,
        }
        if json_schema is not None:
            request["response_format"] = {
                "type": "json_schema",
                "json_schema": {"name": "answer", "strict": True, "schema": json_schema},
            }

        key = hashlib.sha256(json.dumps(request, sort_keys=True).encode()).hexdigest()
        path = self._cache_dir / f"{key}.json"
        if path.exists():
            return json.loads(path.read_text(encoding="utf-8"))["response"]

        for attempt in range(1, MAX_ATTEMPTS + 1):
            try:
                response = self._client.chat.completions.create(**request).model_dump()
                break
            except APIError as error:
                if attempt == MAX_ATTEMPTS:
                    raise
                logger.warning("Gateway error (%s), retry %d: %s", self.model, attempt, error)
                time.sleep(2**attempt)

        finish_reason = response["choices"][0].get("finish_reason")
        if finish_reason != "stop":
            logger.warning(
                "Answer cut short (finish_reason=%s, max_tokens=%d).", finish_reason, max_tokens
            )

        # Written to a temporary file, then renamed: a reader in another thread never sees half.
        temporary = path.with_suffix(f".{threading.get_ident()}.tmp")
        temporary.write_text(
            json.dumps({"request": request, "response": response}, ensure_ascii=False),
            encoding="utf-8",
        )
        temporary.replace(path)
        return response

    def text(self, messages: list[dict[str, Any]], **kwargs: Any) -> str:
        return self.chat(messages, **kwargs)["choices"][0]["message"]["content"] or ""
