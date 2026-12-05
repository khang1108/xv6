"""OpenAI-compatible LLM gateway and deterministic dynamic StubLLMProvider."""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Protocol

import httpx

from app.errors import AppError
from app.security import redact_secrets, validate_provider_base_url

_EVIDENCE_TAG_RE = re.compile(
    r"\[EVIDENCE id=(ev_[a-zA-Z0-9_]+) kind=(\w+) path=([^\s\]]+)(?:[^\]]*symbol=([^\s\]]+))?"
)


@dataclass(slots=True)
class ChatMessage:
    role: str
    content: str | None = None
    tool_calls: list[dict[str, Any]] | None = None
    tool_call_id: str | None = None
    name: str | None = None


@dataclass(slots=True)
class LLMResponse:
    content: str
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    model: str = ""
    usage: dict[str, int] = field(default_factory=dict)
    raw_finish_reason: str | None = None


class LLMProvider(Protocol):
    async def complete(
        self,
        messages: list[dict[str, Any]],
        *,
        tools: list[dict[str, Any]] | None = None,
        response_format: dict[str, Any] | None = None,
        max_tokens: int = 1600,
        temperature: float = 0.2,
    ) -> LLMResponse: ...

    async def test_connection(self) -> tuple[bool, str, int | None, dict[str, str]]: ...


class OpenAICompatibleProvider:
    """Async HTTPX OpenAI-compatible chat completions adapter with capability fallback."""

    def __init__(
        self,
        *,
        base_url: str,
        api_key: str | None,
        model: str,
        timeout_seconds: float = 60.0,
    ) -> None:
        self.base_url = validate_provider_base_url(base_url)
        self.api_key = api_key
        self.model = model.strip()
        self.timeout_seconds = timeout_seconds

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        return headers

    async def complete(
        self,
        messages: list[dict[str, Any]],
        *,
        tools: list[dict[str, Any]] | None = None,
        response_format: dict[str, Any] | None = None,
        max_tokens: int = 1600,
        temperature: float = 0.2,
    ) -> LLMResponse:
        url = f"{self.base_url}/chat/completions"
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "max_tokens": max_tokens,
            "temperature": temperature,
        }
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = "auto"
        if response_format:
            payload["response_format"] = response_format

        try:
            async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
                resp = await client.post(url, headers=self._headers(), json=payload)
        except httpx.TimeoutException as exc:
            raise AppError(
                "PROVIDER_TIMEOUT",
                "Không nhận được phản hồi kịp thời từ model.",
                http_status=504,
                retryable=True,
            ) from exc
        except httpx.RequestError as exc:
            safe_msg = redact_secrets(str(exc), [self.api_key] if self.api_key else ())
            raise AppError(
                "PROVIDER_UNAVAILABLE",
                f"Không thể kết nối tới provider cục bộ/từ xa ({safe_msg[:120]}).",
                http_status=503,
                retryable=True,
            ) from exc

        if resp.status_code in (401, 403):
            raise AppError(
                "PROVIDER_AUTH_FAILED",
                "Xác thực API key thất bại (401/403). Vui lòng kiểm tra lại cấu hình.",
                http_status=400,
                retryable=False,
            )
        if resp.status_code == 429:
            raise AppError(
                "PROVIDER_RATE_LIMIT",
                "Provider đang giới hạn tần suất (429). Bạn có thể thử lại sau ít giây.",
                http_status=429,
                retryable=True,
            )
        if resp.status_code >= 500:
            raise AppError(
                "PROVIDER_UNAVAILABLE",
                f"Provider gặp lỗi máy chủ ({resp.status_code}).",
                http_status=503,
                retryable=True,
            )
        if resp.status_code >= 400:
            body_preview = redact_secrets(resp.text[:240], [self.api_key] if self.api_key else ())
            raise AppError(
                "PROVIDER_BAD_REQUEST",
                f"Provider từ chối yêu cầu ({resp.status_code}): {body_preview}",
                http_status=502,
                retryable=False,
            )

        try:
            data = resp.json()
            choice = data["choices"][0]
            msg = choice["message"]
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise AppError(
                "PROVIDER_INVALID_RESPONSE",
                "Phản hồi từ provider không đúng định dạng chat completions.",
                http_status=502,
                retryable=True,
            ) from exc

        usage_raw = data.get("usage") or {}
        usage = {
            "prompt_tokens": int(usage_raw.get("prompt_tokens", 0) or 0),
            "completion_tokens": int(usage_raw.get("completion_tokens", 0) or 0),
            "total_tokens": int(usage_raw.get("total_tokens", 0) or 0),
        }
        return LLMResponse(
            content=msg.get("content") or "",
            tool_calls=msg.get("tool_calls") or [],
            model=str(data.get("model") or self.model),
            usage=usage,
            raw_finish_reason=choice.get("finish_reason"),
        )

    async def test_connection(self) -> tuple[bool, str, int | None, dict[str, str]]:
        """Explicit connection check with zero lab content."""
        t0 = time.monotonic()
        caps = {"structured_output": "unknown", "tool_calling": "unknown"}
        resp = await self.complete(
            [{"role": "user", "content": "Reply with exactly: OK"}],
            max_tokens=16,
            temperature=0.0,
        )
        latency_ms = int((time.monotonic() - t0) * 1000)
        if not resp.content and not resp.tool_calls:
            return False, "Provider trả về phản hồi rỗng.", latency_ms, caps

        try:
            so_resp = await self.complete(
                [{"role": "user", "content": 'Return JSON object {"pong": true}'}],
                response_format={"type": "json_object"},
                max_tokens=32,
                temperature=0.0,
            )
            parsed = json.loads(so_resp.content)
            caps["structured_output"] = "supported" if isinstance(parsed, dict) else "unsupported"
        except Exception:
            caps["structured_output"] = "unsupported"

        try:
            probe_tools = [
                {
                    "type": "function",
                    "function": {
                        "name": "ping_probe",
                        "description": "Echo probe",
                        "parameters": {"type": "object", "properties": {"v": {"type": "string"}}},
                    },
                }
            ]
            await self.complete(
                [{"role": "user", "content": "Reply with OK without calling tools if not needed."}],
                tools=probe_tools,
                max_tokens=16,
                temperature=0.0,
            )
            caps["tool_calling"] = "supported"
        except Exception:
            caps["tool_calling"] = "unsupported"

        return True, f"Kết nối thành công tới {self.model} ({latency_ms} ms).", latency_ms, caps


class StubLLMProvider:
    """
    Deterministic offline provider that builds outputs dynamically from the actual
    snapshot context & evidence IDs supplied in the prompt (zero hardcoded question bank).
    Supports optional test hooks to simulate timeouts, malformed JSON, or tool usage.
    """

    def __init__(
        self,
        model: str = "stub-local",
        override_handler: Callable[[list[dict[str, Any]], list[dict[str, Any]] | None], LLMResponse | None] | None = None,
    ) -> None:
        self.model = model
        self.override_handler = override_handler

    async def test_connection(self) -> tuple[bool, str, int | None, dict[str, str]]:
        return (
            True,
            "Stub provider cục bộ sẵn sàng (chế độ kiểm thử không cần API key).",
            1,
            {"structured_output": "supported", "tool_calling": "supported"},
        )

    @staticmethod
    def _extract_field(text: str, prefix: str, default: str = "") -> str:
        m = re.search(rf"^{re.escape(prefix)}\s*(.+)$", text, re.MULTILINE)
        return m.group(1).strip() if m else default

    async def complete(
        self,
        messages: list[dict[str, Any]],
        *,
        tools: list[dict[str, Any]] | None = None,
        response_format: dict[str, Any] | None = None,
        max_tokens: int = 1600,
        temperature: float = 0.2,
    ) -> LLMResponse:
        if self.override_handler is not None:
            custom = self.override_handler(messages, tools)
            if custom is not None:
                return custom

        user_msgs = [str(m.get("content") or "") for m in messages if m.get("role") == "user"]
        first_user = user_msgs[0] if user_msgs else ""
        if '"pong"' in first_user:
            return LLMResponse(content='{"pong": true}', model=self.model)

        task = self._extract_field(first_user, "TASK:", "unknown")
        evidences = _EVIDENCE_TAG_RE.findall(first_user)
        source_evs = [e for e in evidences if e[1] in {"source", "diff"}]
        spec_evs = [e for e in evidences if e[1] == "spec"]
        chosen_evs = [e[0] for e in (source_evs[:2] or spec_evs[:2])]

        # Also inspect tool results if a tool loop ran
        tool_msgs = [str(m.get("content") or "") for m in messages if m.get("role") == "tool"]
        for tm in tool_msgs:
            for m_ev in re.findall(r'"evidence_id":\s*"(ev_[a-zA-Z0-9_]+)"', tm):
                if m_ev not in chosen_evs:
                    chosen_evs.append(m_ev)

        if task == "question_generation":
            topic_id = self._extract_field(first_user, "TOPIC_ID:", "lab01:pingpong")
            category = self._extract_field(first_user, "CATEGORY:", "implementation")
            strategy = self._extract_field(first_user, "STRATEGY:", "code_explanation")
            difficulty = self._extract_field(first_user, "DIFFICULTY:", "intermediate")
            variant = self._extract_field(first_user, "VARIANT_SEED:", "1")

            primary_path = source_evs[0][2] if source_evs else (spec_evs[0][2] if spec_evs else "spec")
            primary_sym = next((e[3] for e in source_evs if e[3]), None)
            sym_label = primary_sym or primary_path

            # Extract concrete identifiers from code/spec in prompt for objective concepts
            keywords = re.findall(r"\b[a-zA-Z_][a-zA-Z0-9_]{3,}\b", first_user)
            stop = {"TASK", "TOPIC_ID", "CATEGORY", "STRATEGY", "DIFFICULTY", "EVIDENCE", "kind", "path", "symbol", "side", "lines", "change", "provenance", "SNAPSHOT", "TARGET"}
            unique_kw = []
            for kw in keywords:
                if kw not in stop and not kw.startswith("ev_") and kw not in unique_kw:
                    unique_kw.append(kw)
                if len(unique_kw) >= 4:
                    break

            if category == "theory":
                q_text = (
                    f"[Lượt {variant}] Trong bài {topic_id.split(':')[-1]}, cơ chế liên quan tới {sym_label} "
                    f"hoạt động khi nào và tại sao thiết kế như vậy (điều kiện đóng/chờ/bảo vệ)?"
                )
            elif category == "scenario" and strategy == "output_prediction":
                q_text = (
                    f"[Lượt {variant}] Khi chạy {topic_id.split(':')[-1]} với tham số/ngữ cảnh chuẩn của {primary_path} "
                    f"(liên quan tới {sym_label}), chương trình/kernel sẽ cho ra kết quả và trạng thái gì? Giải thích ngắn gọn từng bước."
                )
            elif category == "scenario":
                q_text = (
                    f"[Lượt {variant}] Giả sử trong {primary_path} tại {sym_label}, một bước đóng/chờ/kiểm tra biên "
                    f"bị bỏ sót hoặc đảo thứ tự thực thi; hệ quả gì sẽ xảy ra?"
                )
            elif strategy == "code_fill_blank":
                q_text = (
                    f"[Lượt {variant}] Xem đoạn mã tóm tắt từ {primary_path} ({sym_label}) dưới đây và điền 1–2 dòng code bị khuyết:\n"
                    f"```c\n"
                    f"// Ngữ cảnh: {primary_path} -> {sym_label}\n"
                    f"if (/* điều kiện hợp lệ / kiểm tra biên */) {{\n"
                    f"  // ___ ĐIỀN 1-2 DÒNG CODE ___ (đóng tài nguyên / xử lý chính / trả kết quả)\n"
                    f"}}\n"
                    f"```"
                )
            else:
                q_text = (
                    f"[Lượt {variant}] Mở tệp {primary_path} (phần {sym_label}) trong IDE để đối chiếu: "
                    f"hãy giải thích luồng xử lý chính và tại sao các bước đóng/chờ/kiểm soát lỗi được đặt ở vị trí đó?"
                )

            payload = {
                "topic_id": topic_id,
                "category": category,
                "strategy": strategy,
                "difficulty": difficulty,
                "text": q_text,
                "objective": f"Giải thích cơ chế và cài đặt của {sym_label} trong {topic_id}",
                "expected_concepts": [
                    {
                        "id": "c_mechanism",
                        "description": f"Cơ chế chính và luồng xử lý của {sym_label} trong {primary_path}",
                        "essential": True,
                    },
                    {
                        "id": "c_boundary",
                        "description": f"Điều kiện dừng, đồng bộ, giải phóng tài nguyên hoặc kiểm tra lỗi liên quan ({', '.join(unique_kw[:2]) or 'state check'})",
                        "essential": True,
                    },
                ],
                "reference_answer": (
                    f"Dựa trên {primary_path} ({sym_label}), triển khai xử lý tuần tự từ khởi tạo đến kiểm tra điều kiện biên "
                    f"và giải phóng tài nguyên/trả kết quả về user hoặc caller an toàn."
                ),
                "possible_misconceptions": [
                    f"Nhầm lẫn phạm vi user space và kernel space hoặc bỏ sót bước đóng/giải phóng trong {sym_label}."
                ],
                "evidence_ids": chosen_evs,
                "assumptions": (
                    [f"Giả định đặt trong ngữ cảnh cấu hình chuẩn của {topic_id} trong snapshot hiện tại."]
                    if category == "scenario"
                    else []
                ),
            }
            return LLMResponse(content=json.dumps(payload, ensure_ascii=False), model=self.model)

        if task == "answer_evaluation":
            answer = self._extract_field(first_user, "LEARNER_ANSWER:", "")
            category = self._extract_field(first_user, "CATEGORY:", "implementation")
            ans_low = answer.lower()
            skill_map = {
                "theory": ["theory"],
                "implementation": ["implementation", "workflow"],
                "scenario": ["scenario", "implementation"],
            }
            skills = skill_map.get(category, ["implementation"])

            if "không chắc" in ans_low or "không biết" in ans_low or len(answer.strip()) < 10:
                payload = {
                    "status": "unclear",
                    "correct_concept_ids": [],
                    "missing_concept_ids": ["c_mechanism", "c_boundary"],
                    "misconceptions": [],
                    "skills_exercised": skills,
                    "short_feedback": "Câu trả lời còn ngắn hoặc chưa rõ ý chính. Bạn có thể giải thích cụ thể hơn cơ chế xử lý?",
                    "suggested_action": "clarify",
                    "follow_up_target": "c_mechanism",
                    "follow_up_question": "Theo bạn, bước khởi tạo và luồng xử lý chính diễn ra qua những thành phần nào?",
                    "evidence_ids": chosen_evs,
                    "confidence_note": None,
                }
            elif "sai hoàn toàn" in ans_low or "không cần" in ans_low or "bỏ qua" in ans_low:
                payload = {
                    "status": "incorrect",
                    "correct_concept_ids": [],
                    "missing_concept_ids": ["c_mechanism", "c_boundary"],
                    "misconceptions": [
                        {
                            "claim": answer[:120],
                            "correction": "Cần kiểm soát chặt chẽ trạng thái, điều kiện biên và tài nguyên theo mã nguồn.",
                            "evidence_ids": chosen_evs,
                        }
                    ],
                    "skills_exercised": skills,
                    "short_feedback": "Nhận định này chưa chính xác so với cơ chế trong mã nguồn. Hãy xem lại điều kiện kiểm soát biên.",
                    "suggested_action": "hint_or_retry",
                    "follow_up_target": "c_mechanism",
                    "follow_up_question": None,
                    "evidence_ids": chosen_evs,
                    "confidence_note": None,
                }
            elif (
                len(answer.strip()) >= 35
                or "đầy đủ" in ans_low
                or "equivalent" in ans_low
                or ("tài nguyên" in ans_low and "lỗi" in ans_low)
                or ("cơ chế" in ans_low and "biên" in ans_low)
            ):
                payload = {
                    "status": "correct",
                    "correct_concept_ids": ["c_mechanism", "c_boundary"],
                    "missing_concept_ids": [],
                    "misconceptions": [],
                    "skills_exercised": skills,
                    "short_feedback": "Chính xác! Bạn đã nắm được cả cơ chế chính lẫn cách kiểm soát điều kiện biên và tài nguyên.",
                    "suggested_action": "consolidate",
                    "follow_up_target": None,
                    "follow_up_question": None,
                    "evidence_ids": chosen_evs,
                    "confidence_note": None,
                }
            else:
                payload = {
                    "status": "partial",
                    "correct_concept_ids": ["c_mechanism"],
                    "missing_concept_ids": ["c_boundary"],
                    "misconceptions": [],
                    "skills_exercised": skills,
                    "short_feedback": "Bạn đã nêu được ý chính về cơ chế; hãy bổ sung thêm điều kiện biên và cách xử lý lỗi/tài nguyên.",
                    "suggested_action": "follow_up",
                    "follow_up_target": "c_boundary",
                    "follow_up_question": "Khi gặp điều kiện biên hoặc kết thúc luồng xử lý, chương trình/kernel kiểm tra và giải phóng tài nguyên ra sao?",
                    "evidence_ids": chosen_evs,
                    "confidence_note": None,
                }
            return LLMResponse(content=json.dumps(payload, ensure_ascii=False), model=self.model)

        if task == "follow_up":
            target = self._extract_field(first_user, "FOLLOW_UP_TARGET:", "c_boundary")
            payload = {
                "question_text": f"Hãy phân tích sâu hơn khía cạnh {target}: điều kiện dừng hoặc giải phóng tài nguyên nào là bắt buộc?",
                "target_concept_ids": [target],
                "evidence_ids": chosen_evs,
            }
            return LLMResponse(content=json.dumps(payload, ensure_ascii=False), model=self.model)

        if task == "hint_generation":
            lvl = int(self._extract_field(first_user, "HINT_LEVEL:", "1") or 1)
            texts = {
                1: "Gợi ý mức 1 (Khái niệm): Hãy xác định vai trò của cơ chế OS và ranh giới trách nhiệm giữa các thành phần liên quan.",
                2: "Gợi ý mức 2 (Cơ chế): Hãy theo dõi luồng truyền dữ liệu / system call và các điều kiện kiểm tra trước khi chuyển trạng thái.",
                3: "Gợi ý mức 3 (Hướng dẫn): Lần lượt trả lời 2 ý: (1) cấu trúc/hàm nào trực tiếp thực thi, (2) điều kiện nào giúp tránh rò rỉ hoặc lỗi biên.",
            }
            payload = {
                "level": lvl,
                "text": texts.get(lvl, texts[1]),
                "evidence_ids": chosen_evs if lvl >= 2 else [],
            }
            return LLMResponse(content=json.dumps(payload, ensure_ascii=False), model=self.model)

        if task == "explanation":
            topic_id = self._extract_field(first_user, "TOPIC_ID:", "lab")
            sym = next((e[3] for e in source_evs if e[3]), topic_id)
            path = source_evs[0][2] if source_evs else "spec"
            payload = {
                "direct_answer": f"Thành phần {sym} trong {path} thực hiện cơ chế cốt lõi của {topic_id} kèm kiểm soát điều kiện biên.",
                "concept": f"Về nguyên lý OS, {topic_id} đảm bảo tính đúng đắn giữa trạng thái tiến trình/bộ nhớ và giao tiếp user-kernel.",
                "implementation_mapping": f"Trong snapshot hiện tại, logic chính nằm ở {path} ({sym}), kết nối với các định nghĩa/khai báo liên quan.",
                "workflow_summary": f"Bước 1: Kiểm tra đầu vào -> Bước 2: Thực thi cơ chế tại {sym} -> Bước 3: Xử lý lỗi/giải phóng và trả kết quả.",
                "edge_cases": [
                    "Tham số đầu vào không hợp lệ hoặc vượt giới hạn trang/bộ đệm",
                    "Đóng file descriptor hoặc giải phóng bộ nhớ/khóa khi thoát sớm",
                ],
                "viva_ready_response": (
                    f"Thưa thầy/cô, ở phần {topic_id}, nhóm em cài đặt logic chính tại {path} ({sym}). "
                    "Hệ thống kiểm tra điều kiện đầu vào trước, thực hiện xử lý cốt lõi theo đúng nguyên lý xv6, "
                    "và đảm bảo dọn dẹp tài nguyên/trạng thái ở mọi nhánh thoát."
                ),
                "assumptions": [],
                "evidence_ids": chosen_evs,
            }
            return LLMResponse(content=json.dumps(payload, ensure_ascii=False), model=self.model)

        if task == "workflow_generation":
            topic_id = self._extract_field(first_user, "TOPIC_ID:", "lab")
            ev1 = chosen_evs[0] if chosen_evs else ""
            ev2 = chosen_evs[1] if len(chosen_evs) > 1 else ev1
            sym = next((e[3] for e in source_evs if e[3]), topic_id.split(":")[-1])
            payload = {
                "title": f"Luồng xử lý tĩnh: {topic_id}",
                "diagram_type": "flowchart",
                "nodes": [
                    {"id": "n1", "label": f"Bắt đầu ({topic_id})", "kind": "entry", "evidence_ids": [ev1] if ev1 else []},
                    {"id": "n2", "label": f"Thực thi {sym}", "kind": "process", "evidence_ids": [ev1] if ev1 else []},
                    {"id": "n3", "label": "Kiểm tra điều kiện biên", "kind": "decision", "evidence_ids": [ev2] if ev2 else []},
                    {"id": "n4", "label": "Hoàn tất & giải phóng", "kind": "exit", "evidence_ids": [ev2] if ev2 else []},
                ],
                "edges": [
                    {"from": "n1", "to": "n2", "label": "gọi hàm", "relation": "calls", "evidence_ids": [ev1] if ev1 else [], "assumption": False},
                    {"from": "n2", "to": "n3", "label": "kiểm tra", "relation": "branch", "evidence_ids": [ev2] if ev2 else [], "assumption": True},
                    {"from": "n3", "to": "n4", "label": "hợp lệ", "relation": "exit", "evidence_ids": [ev2] if ev2 else [], "assumption": False},
                ],
                "assumptions": ["Nhánh kiểm tra điều kiện biên được suy luận tĩnh từ cấu trúc hàm."],
            }
            return LLMResponse(content=json.dumps(payload, ensure_ascii=False), model=self.model)

        return LLMResponse(content="OK", model=self.model)
