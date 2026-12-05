"""Record one real Apertus agent run (native tool calling) for the deck's orchestration figure.

    python deck/agent_run.py rb-steiner-en-newiban

Apertus-70B decides which tool to call; the tools are the pipeline stages. Writes deck/agent_run.json.
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from elsinore import apertus, config, orchestrator  # noqa: E402

doc = sys.argv[1] if len(sys.argv) > 1 else "rb-steiner-en-newiban"
steps = []
_chat = apertus.chat


def timed_chat(*a, **kw):
    t = time.perf_counter()
    m = _chat(*a, **kw)
    steps.append(dict(kind="llm", seconds=round(time.perf_counter() - t, 2),
                      calls=[c["function"]["name"] for c in (m.get("tool_calls") or [])]))
    return m


apertus.chat = timed_chat
orchestrator.apertus.chat = timed_chat
t0 = time.perf_counter()
r = orchestrator.agent_process(doc, verbose=True)
wall = round(time.perf_counter() - t0, 1)
tools = []
for m in r["transcript"]:
    if m.get("role") == "assistant":
        for c in m.get("tool_calls") or []:
            tools.append(dict(name=c["function"]["name"], args=json.loads(c["function"].get("arguments") or "{}")))
    elif m.get("role") == "tool":
        tools[-1]["result"] = json.loads(m["content"])
out = dict(doc_id=doc, model=config.MODEL_AGENT, decision=r["decision"], rationale=r["rationale"], wall_s=wall,
           llm_turns=steps, tools=tools)
(ROOT / "deck" / "agent_run.json").write_text(json.dumps(out, indent=1, ensure_ascii=False, default=str),
                                             encoding="utf-8")
print(json.dumps({k: out[k] for k in ("decision", "rationale", "wall_s")}, ensure_ascii=False))
