"""Thin, cached client for Apertus v1.5 on the CSCS Keera gateway (OpenAI-compatible, vLLM).

* schema-constrained decoding via response_format=json_schema (vLLM guided JSON)
* tool calling for the orchestrator agent (non-thinking models only)
* every response is cached on disk by request hash -> runs are reproducible and auditable
"""
from __future__ import annotations

import hashlib
import json
import random
import time
from typing import Any

import requests

from . import config

_SESSION = requests.Session()


class ApertusError(RuntimeError):
    pass


def _cache_file(payload: dict):
    h = hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:32]
    return config.LLM_CACHE / f"{h}.json"


def chat(messages: list[dict], model: str | None = None, *, schema: dict | None = None,
         tools: list[dict] | None = None, temperature: float = 0.0, max_tokens: int = 2048,
         use_cache: bool = True, retries: int = 5, timeout: int = 240) -> dict:
    """Return the raw `choices[0].message` dict."""
    if not config.KEERA_API_KEY:
        raise ApertusError("KEERA_API_KEY missing (set it in .env)")
    payload: dict[str, Any] = dict(model=model or config.MODEL_EXTRACT, messages=messages,
                                   temperature=temperature, max_tokens=max_tokens, seed=0)
    if schema is not None:
        payload["response_format"] = {"type": "json_schema",
                                      "json_schema": {"name": "output", "schema": schema, "strict": True}}
    if tools:
        payload["tools"] = tools
        payload["tool_choice"] = "auto"
    cf = _cache_file(payload)
    if use_cache and cf.exists():
        return json.loads(cf.read_text(encoding="utf-8"))
    last = None
    for attempt in range(retries):
        try:
            r = _SESSION.post(f"{config.KEERA_BASE_URL}/chat/completions", json=payload, timeout=timeout,
                              headers={"Authorization": f"Bearer {config.KEERA_API_KEY}"})
            if r.status_code == 200:
                msg = r.json()["choices"][0]["message"]
                cf.write_text(json.dumps(msg, ensure_ascii=False), encoding="utf-8")
                return msg
            last = f"HTTP {r.status_code}: {r.text[:300]}"
            if r.status_code in (400, 401, 403, 404, 422):
                break
        except requests.RequestException as e:
            last = repr(e)
        time.sleep(min(60, 2 ** attempt + random.random()))
    raise ApertusError(last)


def chat_json(messages: list[dict], schema: dict, model: str | None = None, **kw) -> dict:
    msg = chat(messages, model=model, schema=schema, **kw)
    txt = (msg.get("content") or "").strip()
    if txt.startswith("```"):
        txt = txt.strip("`").split("\n", 1)[1] if "\n" in txt else txt
    try:
        return json.loads(txt)
    except json.JSONDecodeError:
        pass
    i, j = txt.find("{"), txt.rfind("}")
    if i >= 0 and j > i:
        try:
            return json.loads(txt[i:j + 1])
        except json.JSONDecodeError:
            pass
    return _repair_truncated(txt[max(i, 0):])


def _repair_truncated(txt: str) -> dict:
    """Recover a JSON object cut off mid-generation (max_tokens / degenerate repetition):
    drop the trailing partial element, then close open brackets."""
    for cut in range(len(txt), 0, -1):
        if txt[cut - 1] not in ',"]}0123456789el':  # cheap pruning: only try plausible end points
            continue
        head = txt[:cut].rstrip().rstrip(",")
        stack, in_str, esc = [], False, False
        for ch in head:
            if in_str:
                esc = (ch == "\\") and not esc
                if ch == '"' and not esc:
                    in_str = False
                continue
            if ch == '"':
                in_str = True
            elif ch in "[{":
                stack.append("]" if ch == "[" else "}")
            elif ch in "]}" and stack:
                stack.pop()
        if in_str:
            continue
        try:
            return json.loads(head + "".join(reversed(stack)))
        except json.JSONDecodeError:
            continue
    raise json.JSONDecodeError("unrecoverable", txt, 0)


def strict_schema(model_cls) -> dict:
    """Pydantic JSON schema -> strict JSON schema accepted by vLLM guided decoding."""
    s = model_cls.model_json_schema()

    def fix(node):
        if isinstance(node, dict):
            node.pop("title", None)
            node.pop("default", None)
            if node.get("type") == "object" and "properties" in node:
                node["required"] = list(node["properties"].keys())
                node["additionalProperties"] = False
            for v in node.values():
                fix(v)
        elif isinstance(node, list):
            for v in node:
                fix(v)
    fix(s)
    return s
