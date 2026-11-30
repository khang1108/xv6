"""Structured LLM task runner with prompt composition, tool loop, JSON validation, and bounded repair/retry."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, TypeVar

from pydantic import BaseModel, ValidationError

from app.config import AppConfig
from app.errors import AppError
from app.knowledge.retriever import SnapshotToolExecutor
from app.llm.gateway import LLMProvider, LLMResponse

T = TypeVar("T", bound=BaseModel)
PROMPT_VERSION = "v1"
_TRANSIENT_CODES = {"PROVIDER_TIMEOUT", "PROVIDER_UNAVAILABLE", "PROVIDER_RATE_LIMIT"}


def load_prompt(cfg: AppConfig, template_name: str) -> str:
    shared = (cfg.prompts_dir / PROMPT_VERSION / "shared_rules.md").read_text(encoding="utf-8")
    task = (cfg.prompts_dir / PROMPT_VERSION / f"{template_name}.md").read_text(encoding="utf-8")
    return f"{shared.strip()}\n\n---\nTask instructions ({template_name}):\n{task.strip()}"


def extract_json_payload(raw_text: str) -> Any:
    """Parse JSON from raw response text, handling ```json fences or surrounding prose."""
    cleaned = raw_text.strip()
    if not cleaned:
        raise ValueError("Empty response")

    # Direct parse first
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        pass

    # Strip markdown code fence
    fence = re.search(r"```(?:json)?\s*([\s\S]*?)```", cleaned, re.IGNORECASE)
    if fence:
        inner = fence.group(1).strip()
        try:
            return json.loads(inner)
        except json.JSONDecodeError:
            pass

    # Fallback: first { ... } block
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start != -1 and end > start:
        return json.loads(cleaned[start : end + 1])

    raise ValueError("No valid JSON object found in model output")


async def run_structured_task(
    *,
    provider: LLMProvider,
    cfg: AppConfig,
    template_name: str,
    user_payload: str,
    schema_cls: type[T],
    structured_output_supported: str = "unknown",
    tool_calling_supported: str = "unknown",
    tool_executor: SnapshotToolExecutor | None = None,
    max_tokens: int = 1600,
    temperature: float = 0.2,
) -> tuple[T, dict[str, Any]]:
    """
    Execute a structured LLM task with:
    - optional bounded read-only tool loop (up to cfg.max_tool_rounds)
    - at most 1 transient retry on timeout/5xx/429 (never on 401/403)
    - at most 1 bounded repair round on malformed JSON or Pydantic schema error
    """
    system_prompt = load_prompt(cfg, template_name)
    messages: list[dict[str, Any]] = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_payload},
    ]

    use_tools = (
        tool_executor is not None
        and tool_calling_supported in {"supported", "unknown"}
    )
    tools = SnapshotToolExecutor.TOOL_SPECS if use_tools else None
    response_format = {"type": "json_object"} if structured_output_supported == "supported" else None

    async def _call_with_transient_retry(
        msgs: list[dict[str, Any]],
        *,
        allow_tools: bool,
    ) -> LLMResponse:
        last_err: AppError | None = None
        for attempt in range(2):  # 1 initial + max 1 transient retry
            try:
                return await provider.complete(
                    msgs,
                    tools=tools if allow_tools else None,
                    response_format=response_format,
                    max_tokens=max_tokens,
                    temperature=temperature,
                )
            except AppError as exc:
                last_err = exc
                if exc.code not in _TRANSIENT_CODES or attempt >= 1:
                    raise
        assert last_err is not None
        raise last_err

    # Bounded tool-calling rounds
    resp = await _call_with_transient_retry(messages, allow_tools=use_tools)
    rounds = 0
    while resp.tool_calls and use_tools and tool_executor is not None and rounds < cfg.max_tool_rounds:
        rounds += 1
        messages.append(
            {
                "role": "assistant",
                "content": resp.content or None,
                "tool_calls": resp.tool_calls,
            }
        )
        for tc in resp.tool_calls:
            fn = tc.get("function") or {}
            tname = str(fn.get("name") or "")
            raw_arg_str = fn.get("arguments") or "{}"
            try:
                parsed_args = json.loads(raw_arg_str) if isinstance(raw_arg_str, str) else dict(raw_arg_str)
            except Exception:
                parsed_args = {}
            tresult = tool_executor.execute(tname, parsed_args)
            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": tc.get("id") or f"call_{rounds}_{tname}",
                    "name": tname,
                    "content": json.dumps(tresult, ensure_ascii=False),
                }
            )
        resp = await _call_with_transient_retry(messages, allow_tools=(rounds < cfg.max_tool_rounds))

    # Validate JSON -> bounded 1 repair attempt if invalid
    parse_error: str | None = None
    for repair_idx in range(2):
        try:
            obj = extract_json_payload(resp.content)
            validated = schema_cls.model_validate(obj)
            meta = {
                "model": resp.model or getattr(provider, "model", "unknown"),
                "usage": resp.usage,
                "tool_rounds": rounds,
                "tool_calls": tool_executor.calls_made if tool_executor else 0,
                "repair_used": repair_idx > 0,
            }
            return validated, meta
        except (ValueError, ValidationError) as exc:
            parse_error = str(exc)[:300]
            if repair_idx == 1:
                break
            messages.append({"role": "assistant", "content": resp.content})
            messages.append(
                {
                    "role": "user",
                    "content": (
                        f"Your previous output was not valid JSON for the required schema ({parse_error}). "
                        "Reply ONLY with a valid JSON object matching the schema. Do not include markdown prose."
                    ),
                }
            )
            resp = await _call_with_transient_retry(messages, allow_tools=False)

    raise AppError(
        "PROVIDER_INVALID_JSON",
        "Model trả về định dạng JSON không hợp lệ sau khi thử sửa.",
        http_status=502,
        retryable=True,
    )
