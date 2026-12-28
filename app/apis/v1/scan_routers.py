"""처방 등록 API (명세 6장). 담당: 채민

로직은 `app/services/scan_service.py`에 있고, 여기서는 그 함수를 불러 연결합니다.
"""

from collections.abc import Awaitable, Callable
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Body, Depends, File, Form, Response, UploadFile, status
from fastapi.exceptions import RequestValidationError
from pydantic import ValidationError
from starlette.concurrency import run_in_threadpool

from app.core.exceptions import VALIDATION_MESSAGE, AppError, ErrorCode
from app.core.queue import enqueue_scan
from app.core.utils.kst import kst_day_start
from app.dependencies.scan import get_create_prescription, get_file_store_dep, get_fill_default_meals, get_scan_deps
from app.dependencies.security import get_request_user
from app.dtos.dose_condition import DoseConditionUpdated, DoseConditionUpdateRequest
from app.dtos.prescription import PrescriptionCreated
from app.dtos.scan import (
    ConfirmRequest,
    ConfirmResponse,
    DocType,
    ScanCreatedResponse,
    ScanDocTypeRequest,
    ScanDocTypeResponse,
    ScanEditRequest,
    ScanOcrDoneResponse,
    ScanStatusResponse,
)
from app.models.users import User
from app.repositories.scan_contracts import ScanStateError
from app.services import dose_condition_service, scan_service
from app.services.demo_limits import ensure_not_demo
from app.services.dose_condition_service import DoseConditionNotFoundError, DoseConditionValidationError
from app.services.file_store import FileStore
from app.services.prescription_service import PrescriptionValidationError
from app.services.scan_files import NewScan, start_scan
from app.services.scan_service import DAILY_SCAN_LIMIT, Deps, ScanValidationError
from app.services.scan_upload import UploadError, prepare_pages, read_uploads

scan_router = APIRouter(tags=["scans"])


def upload_error(e: UploadError) -> AppError:
    """파일 검사 실패 → 1-1 에러 형식({code, message}). 6-3 상태 코드·문구 그대로."""
    return AppError(e.status_code, e.code, e.message)


# 문서 상태·소유 에러 → (HTTP 상태, 화면 문구). 명세 1-1·6-3 그대로. 다른 회원의 문서도 404
SCAN_STATE_ERRORS: dict[ErrorCode, tuple[int, str]] = {
    ErrorCode.NOT_FOUND: (status.HTTP_404_NOT_FOUND, "처방전을 찾을 수 없어요"),
    ErrorCode.DOCUMENT_NOT_READY: (status.HTTP_409_CONFLICT, "아직 처방전을 읽고 있어요"),
    ErrorCode.DOCUMENT_ALREADY_CONFIRMED: (status.HTTP_409_CONFLICT, "이미 등록된 처방이에요"),
    ErrorCode.DOCUMENT_EXPIRED: (status.HTTP_410_GONE, "파일이 삭제됐어요. 다시 올려 주세요"),
}


def state_error(e: ScanStateError) -> AppError:
    """문서 상태·소유 에러 → 1-1 에러 형식({code, message}). 조회·수정·확정·취소 라우터가 함께 씀."""
    status_code, message = SCAN_STATE_ERRORS[e.code]
    return AppError(status_code, e.code, message)


def validation_error(fields: dict[str, str]) -> AppError:
    """칸별 사유를 담은 422 (명세 1-1)"""
    return AppError(
        status.HTTP_422_UNPROCESSABLE_CONTENT, ErrorCode.VALIDATION_ERROR, VALIDATION_MESSAGE, extra={"fields": fields}
    )


RATE_LIMIT_MESSAGE = "오늘은 더 이상 올릴 수 없어요. 직접 입력해 주세요"


@scan_router.post("/scans", status_code=status.HTTP_202_ACCEPTED, response_model=ScanCreatedResponse)
async def upload_scan(
    user: Annotated[User, Depends(get_request_user)],
    files: Annotated[list[UploadFile], File(description="jpg·png·pdf, 1개 10MB·합계 30MB, 올린 순서대로 페이지 번호")],
    doc_type: Annotated[DocType, Form(description="prescription(처방전) / pill_envelope(약봉투)")],
    background_tasks: BackgroundTasks,
    deps: Annotated[Deps, Depends(get_scan_deps)],
    store: Annotated[FileStore, Depends(get_file_store_dep)],
):
    """처방전·약봉투 파일 업로드 → 읽기 시작 (OCR-001·002, B-1)

    하루 20회 확인 → 파일 검사(크기·형식·암호·손상·페이지 수) → 파일 저장(FileStore) → 문서·페이지 행 →
    읽기 작업을 큐에 넣음(응답 뒤 BackgroundTasks, 워커가 PDF 그리기·OCR) → 202. 검사를 통과한 경우에만 행을 만듭니다(6장 비고).
    """
    ensure_not_demo(user)  # 데모 회원은 사진 업로드를 막음(403, REQ-USER-014)
    now = deps.now()
    # 하루 20회(취소·만료 포함). 파일 검사보다 먼저 해서 막힐 요청의 파일을 열지 않음
    if await deps.repo.count_scans_since(user.id, kst_day_start(now)) >= DAILY_SCAN_LIMIT:
        raise AppError(status.HTTP_429_TOO_MANY_REQUESTS, ErrorCode.RATE_LIMITED, RATE_LIMIT_MESSAGE)
    try:
        uploaded = await read_uploads(files)
        # 파일 검사(PDF 열기)·사진 다시 저장은 무거운 일반 함수라 스레드에서 돌림. 이벤트 루프에서 바로 부르면 그동안
        # 다른 요청(챗봇 답변 흐름 등)이 모두 멈춤
        pages = await run_in_threadpool(prepare_pages, uploaded)
    except UploadError as e:
        raise upload_error(e) from None  # 파일 내용은 메시지·로그에 남기지 않음

    # 저장·행 만들기 중 실패하면 저장한 파일을 지우고 500(start_scan)
    doc = await start_scan(store, deps.repo.create_scan, NewScan(user.id, doc_type, now, uploaded, pages))
    background_tasks.add_task(enqueue_scan, doc.scan_id)  # 커밋·응답 뒤 큐에 넣음(워커가 커밋 전 행을 읽지 않게)
    return ScanCreatedResponse(
        scan_id=doc.scan_id,
        status=doc.status,
        step=doc.step,
        doc_type=doc.doc_type,
        page_count=doc.page_count,
        image_delete_due_at=doc.image_delete_due_at,
    )


@scan_router.get("/scans/{scan_id}", status_code=status.HTTP_200_OK, response_model=ScanStatusResponse)
async def get_scan(
    scan_id: int,
    user: Annotated[User, Depends(get_request_user)],
    deps: Annotated[Deps, Depends(get_scan_deps)],
    fill_meals: Annotated[Callable[[list[dict], int | None], list[dict]], Depends(get_fill_default_meals)],
):
    """진행 상태 또는 인식 결과 (OCR-002·003·004, B-1·B-2)"""
    try:
        return await scan_service.get_scan(deps, scan_id, user.id, fill_default_meals=fill_meals)
    except ScanStateError as e:
        raise state_error(e) from None


@scan_router.patch("/scans/{scan_id}", status_code=status.HTTP_200_OK)
async def update_scan(
    scan_id: int,
    body: Annotated[dict, Body(description="고친 값(ScanEditRequest) 또는 {doc_type}만")],
    response: Response,
    background_tasks: BackgroundTasks,
    user: Annotated[User, Depends(get_request_user)],
    deps: Annotated[Deps, Depends(get_scan_deps)],
    fill_meals: Annotated[Callable[[list[dict], int | None], list[dict]], Depends(get_fill_default_meals)],
) -> ScanOcrDoneResponse | ScanDocTypeResponse:
    """인식 결과 수정·문서 종류 다시 고르기, 다시 읽으면 202 (OCR-001·004, B-2)"""
    if not body:
        raise validation_error({"body": "고칠 내용을 보내 주세요"})
    if "doc_type" in body and len(body) > 1:
        raise validation_error({"doc_type": "문서 종류와 고친 값은 함께 보낼 수 없어요"})
    # 본문 검사만 422로 바꿈. 응답을 만들다 난 검사 오류는 서버 오류라 그대로 둠
    try:
        req = ScanDocTypeRequest.model_validate(body) if "doc_type" in body else ScanEditRequest.model_validate(body)
    except ValidationError as e:
        raise RequestValidationError(e.errors()) from None  # 공용 422 처리기가 칸 키(drugs[0].line_no)로 바꿈
    if isinstance(req, ScanEditRequest) and not req.model_fields_set:
        raise validation_error({"body": "고칠 내용을 보내 주세요"})  # 모르는 칸만 온 경우
    try:
        if isinstance(req, ScanDocTypeRequest):
            result = await scan_service.repick_doc_type(
                deps, scan_id, user.id, req.doc_type, schedule=background_tasks.add_task
            )
            response.status_code = status.HTTP_202_ACCEPTED
            return result
        return await scan_service.save_edits(deps, scan_id, user.id, req, fill_default_meals=fill_meals)
    except ScanValidationError as e:
        raise validation_error(e.fields) from None
    except ScanStateError as e:
        raise state_error(e) from None


@scan_router.get(
    "/scans/{scan_id}/pages/{page_no}/image",
    status_code=status.HTTP_200_OK,
    response_class=Response,
    responses={200: {"content": {"image/jpeg": {}, "image/png": {}}}},
)
async def get_scan_page_image(
    scan_id: int,
    page_no: int,
    user: Annotated[User, Depends(get_request_user)],
    deps: Annotated[Deps, Depends(get_scan_deps)],
):
    """원본 페이지 이미지, `Cache-Control: no-store` (OCR-004, B-2)

    S3여도 공개 주소를 주지 않고 서버가 읽어서 내려줍니다(11/27 안건 3).
    """
    try:
        image, media_type = await scan_service.get_page_image(deps, scan_id, page_no, user.id)
    except ScanStateError as e:
        raise state_error(e) from None
    return Response(content=image, media_type=media_type, headers={"Cache-Control": "no-store"})


@scan_router.post("/scans/{scan_id}/confirm", status_code=status.HTTP_201_CREATED, response_model=ConfirmResponse)
async def confirm_scan(
    scan_id: int,
    body: ConfirmRequest,
    background_tasks: BackgroundTasks,
    user: Annotated[User, Depends(get_request_user)],
    deps: Annotated[Deps, Depends(get_scan_deps)],
    create_prescription: Annotated[Callable[..., Awaitable[PrescriptionCreated]], Depends(get_create_prescription)],
):
    """확정 → `create_prescription()` → 원본 삭제 (OCR-004, B-2)"""
    try:
        return await scan_service.confirm_scan(
            deps, scan_id, user.id, body, create_prescription, background_tasks=background_tasks
        )
    except PrescriptionValidationError as e:
        raise validation_error(e.fields) from None
    except ScanStateError as e:
        raise state_error(e) from None


@scan_router.delete("/scans/{scan_id}", status_code=status.HTTP_204_NO_CONTENT)
async def cancel_scan(
    scan_id: int,
    user: Annotated[User, Depends(get_request_user)],
    deps: Annotated[Deps, Depends(get_scan_deps)],
):
    """읽는 중 취소 → 작업 중단·원본 바로 삭제 (OCR-002, NFR-004, B-1·B-2)"""
    try:
        await scan_service.cancel_scan(deps, scan_id, user.id)
    except ScanStateError as e:
        raise state_error(e) from None
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@scan_router.patch(
    "/dose-conditions/{condition_id}", status_code=status.HTTP_200_OK, response_model=DoseConditionUpdated
)
async def update_dose_condition(
    condition_id: int,
    body: DoseConditionUpdateRequest,
    user: Annotated[User, Depends(get_request_user)],
):
    """'복용 조건 확인 필요' 회차를 회원이 고름 → 시간표·복용 기록 재계산 (MED-008, B-2·A-2·C-2)"""
    try:
        return await dose_condition_service.update_dose_condition(condition_id, user.id, body)
    except DoseConditionValidationError as e:
        raise validation_error(e.fields) from None
    except PrescriptionValidationError as e:
        # 동시에 고른 두 회차가 같은 시각이면 약 행 잠금 뒤 recalculate_schedule()이 막음(#166 리뷰)
        raise validation_error(e.fields) from None
    except DoseConditionNotFoundError:
        raise AppError(status.HTTP_404_NOT_FOUND, ErrorCode.NOT_FOUND, "복용 조건을 찾을 수 없어요") from None
