"""처방·내 약 API (명세 4장 직접 입력, 5장 조회).

담당: `POST /prescriptions`·`PATCH /prescriptions/{prescription_id}`(4-11)는 민정, 조회 셋은 설아.
가이드(`/prescriptions/{prescription_id}/guides`)는 `guide_routers.py`에 있습니다.
"""

from typing import Annotated, Literal

from fastapi import APIRouter, BackgroundTasks, Depends, Query, status
from tortoise.transactions import in_transaction

from app.core.exceptions import VALIDATION_MESSAGE, AppError, ErrorCode
from app.dependencies.security import get_request_user
from app.dtos.prescription import (
    ManualPrescriptionRequest,
    ManualPrescriptionResponse,
    PrescriptionDetailResponse,
    PrescriptionItemDetailResponse,
    PrescriptionListResponse,
    PrescriptionUpdateRequest,
)
from app.models.users import User
from app.services.demo_limits import ensure_not_demo
from app.services.prescription_edit_service import delete_prescription, update_prescription
from app.services.prescription_query import (
    PrescriptionItemNotFoundError,
    PrescriptionNotFoundError,
    get_prescription_detail,
    get_prescription_item_detail,
    list_prescriptions,
)
from app.services.prescription_service import (
    PrescriptionValidationError,
    build_manual_response,
    create_prescription,
)

prescription_router = APIRouter(tags=["prescriptions"])


@prescription_router.post(
    "/prescriptions", response_model=ManualPrescriptionResponse, status_code=status.HTTP_201_CREATED
)
async def create_manual_prescription(
    body: ManualPrescriptionRequest,
    background_tasks: BackgroundTasks,
    user: Annotated[User, Depends(get_request_user)],
) -> ManualPrescriptionResponse:
    """처방 직접 입력 → `create_prescription()` (MED-001, B-1). 구현: 민정

    블록이 끝나면 커밋되고, 에러가 나면 처방·시간표·복용 기록·가이드 행이 모두 취소됩니다(4-9 #22).
    가이드 생성 작업은 응답을 보낸 뒤 시작됩니다(7-7).
    """
    try:
        async with in_transaction() as conn:
            created = await create_prescription(
                conn,
                user.id,
                body.model_dump(mode="json"),
                source="manual",
                background_tasks=background_tasks,
            )
    except PrescriptionValidationError as e:
        raise AppError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            ErrorCode.VALIDATION_ERROR,
            VALIDATION_MESSAGE,
            extra={"fields": e.fields},
        ) from None
    return build_manual_response(created)


@prescription_router.get("/prescriptions", response_model=PrescriptionListResponse, status_code=status.HTTP_200_OK)
async def get_prescriptions(
    user: Annotated[User, Depends(get_request_user)],
    tab: Literal["active", "ended"] = Query("active"),
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=100),
) -> PrescriptionListResponse:
    """처방 목록, 복용 중 / 종료 (MED-002, C-1). 구현: 설아"""
    return await list_prescriptions(user.id, tab=tab, page=page, size=size)


@prescription_router.get(
    "/prescriptions/{prescription_id}", response_model=PrescriptionDetailResponse, status_code=status.HTTP_200_OK
)
async def get_prescription(
    prescription_id: int, user: Annotated[User, Depends(get_request_user)]
) -> PrescriptionDetailResponse:
    """처방 상세: 약·복용 조건·시간표 (MED-002, C-1). 구현: 설아"""
    try:
        return await get_prescription_detail(prescription_id, user_id=user.id)
    except PrescriptionNotFoundError:
        raise AppError(status.HTTP_404_NOT_FOUND, ErrorCode.NOT_FOUND, "처방을 찾을 수 없어요") from None


@prescription_router.patch(
    "/prescriptions/{prescription_id}", response_model=PrescriptionDetailResponse, status_code=status.HTTP_200_OK
)
async def patch_prescription(
    prescription_id: int, body: PrescriptionUpdateRequest, user: Annotated[User, Depends(get_request_user)]
) -> PrescriptionDetailResponse:
    """처방 수정: 처방 정보·약마다 1회 용량 문구·복용 일수 (MED-004, 명세 4-11). 구현: 민정"""
    try:
        await update_prescription(user.id, prescription_id, body)
    except PrescriptionNotFoundError:
        raise AppError(status.HTTP_404_NOT_FOUND, ErrorCode.NOT_FOUND, "처방을 찾을 수 없어요") from None
    except PrescriptionItemNotFoundError:
        raise AppError(status.HTTP_404_NOT_FOUND, ErrorCode.NOT_FOUND, "약 정보를 찾을 수 없어요") from None
    except PrescriptionValidationError as e:
        raise AppError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            ErrorCode.VALIDATION_ERROR,
            VALIDATION_MESSAGE,
            extra={"fields": e.fields},
        ) from None
    return await get_prescription_detail(prescription_id, user_id=user.id)  # 커밋 뒤 GET 상세와 같은 형식


@prescription_router.delete("/prescriptions/{prescription_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_prescription(prescription_id: int, user: Annotated[User, Depends(get_request_user)]) -> None:
    """처방 삭제: 약·조건·시간표·복용 기록·가이드도 함께 (MED-004, 명세 4-11). 구현: 민정"""
    ensure_not_demo(user)  # 데모 회원은 삭제를 막음(403, 만들고 지우기로 직접 입력 하루 3회를 넘기지 않게, USER-014)
    try:
        await delete_prescription(user.id, prescription_id)
    except PrescriptionNotFoundError:
        raise AppError(status.HTTP_404_NOT_FOUND, ErrorCode.NOT_FOUND, "처방을 찾을 수 없어요") from None


@prescription_router.get(
    "/prescription-items/{prescription_item_id}",
    response_model=PrescriptionItemDetailResponse,
    status_code=status.HTTP_200_OK,
)
async def get_prescription_item(
    prescription_item_id: int, user: Annotated[User, Depends(get_request_user)]
) -> PrescriptionItemDetailResponse:
    """약 상세: 내 복용 정보 + 공공데이터 (MED-002, OCR-005, C-2). 구현: 설아"""
    try:
        return await get_prescription_item_detail(prescription_item_id, user_id=user.id)
    except PrescriptionItemNotFoundError:
        raise AppError(status.HTTP_404_NOT_FOUND, ErrorCode.NOT_FOUND, "약 정보를 찾을 수 없어요") from None
