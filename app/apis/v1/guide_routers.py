"""7장 가이드 API (명세서 7-1 ~ 7-3). 담당: AI B 유정

- 가이드는 처방 저장 시 자동 생성됩니다(`7-7 start_guide_generation`). 이 모듈은 조회와 재시도만 담당합니다.
- 다른 회원의 처방은 `403`이 아닌 `404`로 응답합니다(AGENTS.md 5장).
"""

from typing import Annotated, Any

from fastapi import APIRouter, BackgroundTasks, Depends, Query, status

from app.core.exceptions import AppError, ErrorCode
from app.dependencies.security import get_request_user
from app.models.users import User
from app.services import guide_query
from app.services.guide_query import GuideNotFailedError
from app.services.prescription_query import PrescriptionNotFoundError

guide_router = APIRouter(tags=["guides"])

NOT_FOUND_MESSAGE = "처방을 찾을 수 없어요"


@guide_router.get("/prescriptions/{prescription_id}/guides", status_code=status.HTTP_200_OK)
async def get_prescription_guides(
    prescription_id: int, user: Annotated[User, Depends(get_request_user)]
) -> dict[str, Any]:
    """7-1 처방 하나의 복약·생활습관 가이드 (GUIDE-001·002·004·006·007, D-2)."""
    try:
        return await guide_query.get_prescription_guides(prescription_id, user_id=user.id)
    except PrescriptionNotFoundError:
        raise AppError(status.HTTP_404_NOT_FOUND, ErrorCode.NOT_FOUND, NOT_FOUND_MESSAGE) from None


@guide_router.post("/prescriptions/{prescription_id}/guides/retry", status_code=status.HTTP_202_ACCEPTED)
async def retry_prescription_guides(
    prescription_id: int, background_tasks: BackgroundTasks, user: Annotated[User, Depends(get_request_user)]
) -> dict[str, Any]:
    """7-2 실패한 가이드 다시 시도 (GUIDE-007, D-2)."""
    try:
        return await guide_query.retry_guides(prescription_id, user_id=user.id, background_tasks=background_tasks)
    except PrescriptionNotFoundError:
        raise AppError(status.HTTP_404_NOT_FOUND, ErrorCode.NOT_FOUND, NOT_FOUND_MESSAGE) from None
    except GuideNotFailedError:
        raise AppError(
            status.HTTP_409_CONFLICT, ErrorCode.GUIDE_NOT_FAILED, "이미 가이드를 만들었거나 만들고 있어요"
        ) from None


@guide_router.get("/guides", status_code=status.HTTP_200_OK)
async def list_guides(
    user: Annotated[User, Depends(get_request_user)],
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=100),
) -> dict[str, Any]:
    """7-3 내 가이드 목록 (GUIDE-004, D-1)."""
    return await guide_query.list_guides(user.id, page=page, size=size)
