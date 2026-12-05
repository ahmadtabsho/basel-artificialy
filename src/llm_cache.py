"""Disk-cached OpenAI-compatible client for Apertus with strict JSON Schema support."""

from __future__ import annotations

import hashlib
import json
import logging
import threading
import time
from pathlib import Path
from typing import Any

from openai import APIError, OpenAI

logger = logging.getLogger(__name__)

MAX_ATTEMPTS = 4
RANDOM_SEED = 0


def strict_json_schema(schema: dict[str, Any]) -> dict[str, Any]:
    """Convert a Pydantic JSON schema into a strict constrained-decoding schema."""
    defs = schema.get("$defs", {})

    def _walk(node: Any) -> Any:
        if isinstance(node, list):
            return [_walk(item) for item in node]
        if not isinstance(node, dict):
            return node
        if "$ref" in node:
            ref_name = node["$ref"].split("/")[-1]
            return _walk(defs[ref_name])
        result = {
            k: _walk(v)
            for k, v in node.items()
            if k not in {"default", "title", "$defs"}
        }
        if result.get("type") == "object" and "properties" in result:
            result["required"] = list(result["properties"])
            result["additionalProperties"] = False
        return result

    return _walk(schema)


class CachedApertusClient:
    """Thread-safe SHA-256 disk-cached client for the Keera Apertus gateway."""

    def __init__(self, base_url: str, api_key: str, model: str, cache_dir: Path) -> None:
        self.model = model
        self._client = OpenAI(base_url=base_url, api_key=api_key, timeout=180.0)
        self._cache_dir = cache_dir
        self._cache_dir.mkdir(parents=True, exist_ok=True)

    def chat_text(
        self,
        messages: list[dict[str, Any]],
        *,
        json_schema: dict[str, Any] | None = None,
        max_tokens: int = 2048,
    ) -> str:
        request: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "temperature": 0.0,
            "seed": RANDOM_SEED,
            "max_tokens": max_tokens,
        }
        if json_schema is not None:
            request["response_format"] = {
                "type": "json_schema",
                "json_schema": {
                    "name": "answer",
                    "strict": True,
                    "schema": strict_json_schema(json_schema),
                },
            }
        else:
            request["response_format"] = {"type": "json_object"}

        key = hashlib.sha256(json.dumps(request, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()
        path = self._cache_dir / f"{key}.json"
        if path.exists():
            cached = json.loads(path.read_text(encoding="utf-8"))
            return cached["response"]["choices"][0]["message"]["content"] or ""

        response_dict: dict[str, Any] | None = None
        for attempt in range(1, MAX_ATTEMPTS + 1):
            try:
                response_dict = self._client.chat.completions.create(**request).model_dump()
                break
            except APIError as err:
                if attempt == MAX_ATTEMPTS:
                    raise
                logger.warning("Gateway error (%s) retry %d: %s", self.model, attempt, err)
                time.sleep(2**attempt)

        assert response_dict is not None
        tmp = path.with_suffix(f".{threading.get_ident()}.tmp")
        tmp.write_text(
            json.dumps({"request": request, "response": response_dict}, ensure_ascii=False),
            encoding="utf-8",
        )
        tmp.replace(path)
        return response_dict["choices"][0]["message"]["content"] or ""
