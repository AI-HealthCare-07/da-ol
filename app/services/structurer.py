"""처방 등록 ③ 약 정보 정리 — scan_service.Structurer의 Claude 구현 (#102). 담당: AI A 채민

- 가린 줄(run_scan_job이 mask_lines() 결과로만 만든 "[p1-l3] 글자" 목록)을 프롬프트 parse_document_v1과 함께 보냅니다.
- structured outputs(JSON 스키마)로 LlmDocument 모양을 고정합니다. 형식 검증·1회 재요청·structure_error는 run_scan_job이 맡습니다.
- 호출 기록·동시 호출 제한은 공용 LlmClient(app/core/llm/client.py)가 맡습니다.
"""

from __future__ import annotations

import copy
from typing import Any

from app.core.llm.client import LlmClient
from app.core.llm.prompts import PARSE_DOCUMENT_V1
from app.dtos.scan import DocType
from app.models.enums import LlmPurpose
from app.services.scan_service import LlmDocument

STRUCTURE_MAX_TOKENS = 4096


def _strict(node: Any, *, field_map: bool = False) -> Any:
    """모든 object를 additionalProperties=false로 닫고 모든 속성을 required로 둡니다(없는 값은 null로 받음).
    structured outputs가 받지 않는 title·default·description 키워드는 뺍니다.
    properties 안의 키는 칸 이름이라 title·description이라도 지우지 않습니다."""
    if isinstance(node, dict):
        if field_map:
            return {k: _strict(v) for k, v in node.items()}
        out = {
            k: _strict(v, field_map=(k == "properties"))
            for k, v in node.items()
            if k not in ("title", "default", "description")
        }
        if out.get("type") == "object" and "properties" in out:
            out["additionalProperties"] = False
            out["required"] = list(out["properties"])
        return out
    if isinstance(node, list):
        return [_strict(v) for v in node]
    return node


_SCHEMA = _strict(LlmDocument.model_json_schema())


def llm_document_schema() -> dict:
    return copy.deepcopy(_SCHEMA)


def build_user_content(numbered_lines: list[str], doc_type: DocType) -> str:
    return "\n".join([f"문서 종류: {doc_type.value}", "", *numbered_lines])


class ClaudeStructurer:
    def __init__(self, client: LlmClient):
        self._client = client

    async def structure(self, numbered_lines: list[str], doc_type: DocType, *, user_id: int | None) -> str:
        return await self._client.complete(
            purpose=LlmPurpose.PARSE,
            prompt=PARSE_DOCUMENT_V1,
            user_content=build_user_content(numbered_lines, doc_type),
            user_id=user_id,
            max_tokens=STRUCTURE_MAX_TOKENS,
            json_schema=llm_document_schema(),
        )
