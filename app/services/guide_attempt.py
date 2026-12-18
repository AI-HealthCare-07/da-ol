"""가이드 시도 기록 record_guide_attempt() (API 명세서 6-5, REQ-VERI-006 2차). 담당: AI A 채민

7-7 run_guide_generation()이 가이드(복약·생활습관)의 상태를 마지막으로 바꾸기 직전에 한 번 부릅니다.
문장 원문·약 이름은 저장하지 않고, 실패 종류와 항목 번호만 남깁니다.
저장이 실패해도 예외를 던지지 않습니다(가이드 상태 저장을 막지 않음).
"""

from __future__ import annotations

import logging
from collections.abc import Iterable, Mapping
from typing import Any

from app.models.enums import AttemptType
from app.models.guides import Guide, GuideAttempt

logger = logging.getLogger(__name__)

# detail에 LLM이 쓴 글(약 이름)이 들어가는 실패 종류. 저장할 때 detail을 비웁니다.
_FREE_TEXT_DETAIL_TYPES = frozenset({"unknown_drug"})
_REASON_KEYS = ("type", "prescription_item_id", "item_id", "detail")


def attempt_reasons(fail_reasons: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """verify_guide()의 fail_reasons → 저장할 모양 {type, prescription_item_id, item_id, detail}. drug_name은 뺍니다."""
    saved = []
    for reason in fail_reasons:
        row = {key: reason.get(key) for key in _REASON_KEYS}
        if row["type"] in _FREE_TEXT_DETAIL_TYPES:
            row["detail"] = None
        saved.append(row)
    return saved


async def record_guide_attempt(
    guide_id: int,
    *,
    attempt_type: AttemptType,
    prompt_version_id: int | None,
    result: Mapping[str, Any] | None = None,
    error: BaseException | None = None,
) -> None:
    """이번 시도를 guide_attempts에 한 줄 남깁니다. result가 없으면 검증까지 못 간 시도(verify_passed=NULL).

    생성 도중 가이드가 지워졌으면(24시간 지난 데모 회원 정리, REQ-USER-014) 경고만 남기고 넘어갑니다.
    """
    try:
        if not await Guide.filter(id=guide_id).exists():
            logger.warning("guide deleted, attempt skipped: guide_id=%s", guide_id)
            return
        last = (
            await GuideAttempt.filter(guide_id=guide_id)
            .order_by("-attempt_no")
            .first()
            .values_list("attempt_no", flat=True)
        )
        attempt_no = (last or 0) + 1
        await GuideAttempt.create(
            guide_id=guide_id,
            attempt_no=attempt_no,
            attempt_type=attempt_type,
            verify_passed=result["passed"] if result is not None else None,
            failure_reasons=attempt_reasons(result["fail_reasons"]) if result is not None else None,
            error_message=type(error).__name__[:300] if error is not None else None,
            prompt_version_id=prompt_version_id,
            verify_ms=result.get("duration_ms") if result is not None else None,
        )
    except Exception as e:  # 기록 실패는 가이드를 막지 않음 (명세 6-5 에러)
        logger.error("guide attempt not recorded: guide_id=%s error=%s", guide_id, type(e).__name__)
