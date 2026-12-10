"""Asynchronous llama-server client (OpenAI-compatible SSE and reasoning/tool parsing)."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any, AsyncIterator

import httpx


def repair_json_args(raw: str) -> dict[str, Any]:
    """Parse tool-call JSON arguments while tolerating minor wrappers."""
    cleaned = (raw or "").strip()
    if not cleaned:
        return {}
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    try:
        parsed = json.loads(cleaned)
        return parsed if isinstance(parsed, dict) else {"value": parsed}
    except json.JSONDecodeError:
        # Remove trailing commas before } or ]
        fixed = re.sub(r",\s*([}\]])", r"\1", cleaned)
        try:
            parsed = json.loads(fixed)
            return parsed if isinstance(parsed, dict) else {"value": parsed}
        except json.JSONDecodeError:
            return {"_raw_invalid_json": raw}


@dataclass
class StreamResult:
    content: str = ""
    reasoning_content: str = ""
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    usage: dict[str, Any] = field(default_factory=dict)
    timings: dict[str, Any] = field(default_factory=dict)
    finish_reason: str | None = None


class LlamaClient:
    """HTTP/SSE client for the local llama-server."""

    def __init__(self, base_url: str, timeout_s: float = 300.0) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout_s = timeout_s
        self.last_gen_tps: float | None = None
        self.last_prompt_tps: float | None = None

    async def health(self) -> dict[str, Any]:
        async with httpx.AsyncClient(timeout=3.0) as client:
            try:
                r = await client.get(f"{self.base_url}/health")
                online = r.status_code == 200
                data = r.json() if online else {}
                return {"online": online, "details": data}
            except (httpx.HTTPError, ValueError):
                return {"online": False, "details": {}}

    async def slots_status(self) -> dict[str, Any]:
        async with httpx.AsyncClient(timeout=2.0) as client:
            try:
                r = await client.get(f"{self.base_url}/slots")
                if r.status_code != 200:
                    return {"is_processing": False, "slots": []}
                slots = r.json()
                if not isinstance(slots, list):
                    return {"is_processing": False, "slots": []}
                processing = any(bool(s.get("is_processing")) for s in slots if isinstance(s, dict))
                return {"is_processing": processing, "slots": slots}
            except (httpx.HTTPError, ValueError):
                return {"is_processing": False, "slots": []}

    @staticmethod
    def build_chat_template_kwargs(reasoning_effort: str) -> dict[str, Any]:
        if reasoning_effort == "off":
            return {"enable_thinking": False}
        return {"enable_thinking": True, "reasoning_effort": reasoning_effort}

    async def stream_chat(
        self,
        *,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        reasoning_effort: str = "low",
        temperature: float = 0.1,
        max_tokens: int = 8192,
    ) -> AsyncIterator[dict[str, Any]]:
        """Emit incremental events and finally a 'done' event with StreamResult."""
        payload: dict[str, Any] = {
            "model": "qwen4",
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stream": True,
            "stream_options": {"include_usage": True},
            "chat_template_kwargs": self.build_chat_template_kwargs(reasoning_effort),
        }
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = "auto"

        acc_content: list[str] = []
        acc_reasoning: list[str] = []
        tc_builders: dict[int, dict[str, Any]] = {}
        tc_last_reported: dict[int, int] = {}
        tc_name_reported: set[int] = set()
        usage: dict[str, Any] = {}
        timings: dict[str, Any] = {}
        finish_reason: str | None = None
        in_inline_think = False
        pending_tag_buf = ""

        yield {"type": "llm_phase", "phase": "prefill"}

        async with httpx.AsyncClient(timeout=httpx.Timeout(15.0, read=self.timeout_s)) as client:
            async with client.stream("POST", f"{self.base_url}/v1/chat/completions", json=payload) as resp:
                resp.raise_for_status()
                async for line in resp.aiter_lines():
                    if not line or not line.startswith("data:"):
                        continue
                    data_str = line[5:].strip()
                    if data_str == "[DONE]":
                        break
                    try:
                        chunk = json.loads(data_str)
                    except json.JSONDecodeError:
                        continue

                    if isinstance(chunk.get("usage"), dict):
                        usage = chunk["usage"]
                    if isinstance(chunk.get("timings"), dict):
                        timings = chunk["timings"]

                    choices = chunk.get("choices") or []
                    if not choices:
                        continue
                    choice = choices[0]
                    if choice.get("finish_reason"):
                        finish_reason = choice["finish_reason"]
                    delta = choice.get("delta") or {}

                    r_delta = delta.get("reasoning_content") or delta.get("reasoning") or ""
                    if r_delta:
                        acc_reasoning.append(r_delta)
                        yield {"type": "thinking_delta", "delta": r_delta}

                    c_delta = delta.get("content") or ""
                    if c_delta:
                        # Defensive fallback if the server emits <think> inside content
                        combined = pending_tag_buf + c_delta
                        pending_tag_buf = ""
                        while combined:
                            if not in_inline_think:
                                idx = combined.find("<think>")
                                if idx == -1:
                                    # Comprobar posible prefijo parcial de <think>
                                    if "<" in combined and "<think>".startswith(combined[combined.rfind("<") :]):
                                        cut = combined.rfind("<")
                                        text_out = combined[:cut]
                                        pending_tag_buf = combined[cut:]
                                        combined = ""
                                    else:
                                        text_out = combined
                                        combined = ""
                                    if text_out:
                                        acc_content.append(text_out)
                                        yield {"type": "content_delta", "delta": text_out}
                                else:
                                    before = combined[:idx]
                                    if before:
                                        acc_content.append(before)
                                        yield {"type": "content_delta", "delta": before}
                                    in_inline_think = True
                                    combined = combined[idx + len("<think>") :]
                            else:
                                idx = combined.find("</think>")
                                if idx == -1:
                                    if "<" in combined and "</think>".startswith(combined[combined.rfind("<") :]):
                                        cut = combined.rfind("<")
                                        think_out = combined[:cut]
                                        pending_tag_buf = combined[cut:]
                                        combined = ""
                                    else:
                                        think_out = combined
                                        combined = ""
                                    if think_out:
                                        acc_reasoning.append(think_out)
                                        yield {"type": "thinking_delta", "delta": think_out}
                                else:
                                    think_out = combined[:idx]
                                    if think_out:
                                        acc_reasoning.append(think_out)
                                        yield {"type": "thinking_delta", "delta": think_out}
                                    in_inline_think = False
                                    combined = combined[idx + len("</think>") :]

                    for tc_delta in delta.get("tool_calls") or []:
                        idx = int(tc_delta.get("index", 0))
                        slot = tc_builders.setdefault(
                            idx,
                            {
                                "id": tc_delta.get("id") or f"call_{idx}",
                                "type": "function",
                                "function": {"name": "", "arguments": ""},
                            },
                        )
                        if tc_delta.get("id"):
                            slot["id"] = tc_delta["id"]
                        fn = tc_delta.get("function") or {}
                        if fn.get("name"):
                            slot["function"]["name"] += fn["name"]
                        if fn.get("arguments"):
                            slot["function"]["arguments"] += fn["arguments"]

                        cur_name = slot["function"]["name"]
                        cur_args = slot["function"]["arguments"]
                        cur_len = len(cur_args)
                        prev_len = tc_last_reported.get(idx, 0)
                        if (cur_name and idx not in tc_name_reported) or (cur_len - prev_len >= 150):
                            if cur_name:
                                tc_name_reported.add(idx)
                            tc_last_reported[idx] = cur_len
                            yield {
                                "type": "tool_call_progress",
                                "index": idx,
                                "name": cur_name or "tool",
                                "chars": cur_len,
                                "preview": cur_args[-200:],
                            }

        if pending_tag_buf:
            if in_inline_think:
                acc_reasoning.append(pending_tag_buf)
                yield {"type": "thinking_delta", "delta": pending_tag_buf}
            else:
                acc_content.append(pending_tag_buf)
                yield {"type": "content_delta", "delta": pending_tag_buf}

        if timings.get("predicted_per_second"):
            self.last_gen_tps = round(float(timings["predicted_per_second"]), 2)
        if timings.get("prompt_per_second"):
            self.last_prompt_tps = round(float(timings["prompt_per_second"]), 2)

        ordered_tcs = [tc_builders[k] for k in sorted(tc_builders)]
        yield {
            "type": "done",
            "result": StreamResult(
                content="".join(acc_content),
                reasoning_content="".join(acc_reasoning),
                tool_calls=ordered_tcs,
                usage=usage,
                timings=timings,
                finish_reason=finish_reason,
            ),
        }
