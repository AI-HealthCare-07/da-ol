"""명세 1-1 에러 응답 형식 `{"code": ..., "message": ...}`을 내려주는 공용 예외. 모든 에러가 이 형식으로 나갑니다."""

import logging
import traceback
from enum import StrEnum
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import ORJSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.services.log_store import extract_user_id, safe_path, schedule_error_log

logger = logging.getLogger("daol.error")
APP_DIR = Path(__file__).resolve().parents[1]  # app/ 폴더


class ErrorCode(StrEnum):
    """에러 코드. 프론트가 이 값으로 화면 처리를 나누므로 글자로 직접 쓰지 않고 여기서 꺼내 씁니다."""

    # 1-1 공통
    UNAUTHORIZED = "UNAUTHORIZED"
    PROFILE_REQUIRED = "PROFILE_REQUIRED"
    NOT_FOUND = "NOT_FOUND"
    METHOD_NOT_ALLOWED = "METHOD_NOT_ALLOWED"
    VALIDATION_ERROR = "VALIDATION_ERROR"
    RATE_LIMITED = "RATE_LIMITED"
    DEMO_UNAVAILABLE = "DEMO_UNAVAILABLE"  # 503 데모 계정으로 둘러보기를 지금 쓸 수 없음 (명세 4-0, REQ-USER-014)
    DEMO_NOT_ALLOWED = "DEMO_NOT_ALLOWED"  # 403 데모 회원이 데모에서 막은 기능을 부름 (명세 4-0, REQ-USER-014)
    DEMO_CLOSED = "DEMO_CLOSED"  # 429 데모 전체 하루 AI 사용량 상한을 넘음 (명세 4-0, REQ-USER-014)
    EXTERNAL_API_ERROR = "EXTERNAL_API_ERROR"
    INTERNAL_ERROR = "INTERNAL_ERROR"
    ADMIN_REQUIRED = "ADMIN_REQUIRED"  # 403 관리자 허용 목록에 없는 회원 (REQ-NFR-010 확장)

    # 4-0 인증·회원 / 복용 기록 / 처방 직접 입력
    KAKAO_AUTH_FAILED = "KAKAO_AUTH_FAILED"
    REJOIN_RESTRICTED = "REJOIN_RESTRICTED"
    REFRESH_TOKEN_EXPIRED = "REFRESH_TOKEN_EXPIRED"
    PROFILE_ALREADY_COMPLETED = "PROFILE_ALREADY_COMPLETED"
    NICKNAME_ALREADY_EXISTS = "NICKNAME_ALREADY_EXISTS"
    INTAKE_EDIT_EXPIRED = "INTAKE_EDIT_EXPIRED"
    INTAKE_FUTURE_DATE = "INTAKE_FUTURE_DATE"
    DRUG_NOT_FOUND = "DRUG_NOT_FOUND"
    PRESCRIPTION_ALREADY_ENDED = "PRESCRIPTION_ALREADY_ENDED"

    # 6-3 처방 등록
    FILE_TOO_LARGE = "FILE_TOO_LARGE"
    UNSUPPORTED_FILE_TYPE = "UNSUPPORTED_FILE_TYPE"
    ENCRYPTED_PDF = "ENCRYPTED_PDF"
    INVALID_FILE = "INVALID_FILE"
    TOO_MANY_PAGES = "TOO_MANY_PAGES"
    DOCUMENT_NOT_READY = "DOCUMENT_NOT_READY"
    DOCUMENT_ALREADY_CONFIRMED = "DOCUMENT_ALREADY_CONFIRMED"
    DOCUMENT_EXPIRED = "DOCUMENT_EXPIRED"

    # 7 가이드·챗봇
    GUIDE_NOT_FAILED = "GUIDE_NOT_FAILED"
    GUIDE_NOT_COMPLETED = "GUIDE_NOT_COMPLETED"  # 7-2-1 다시 만들기 (2차)
    ANSWER_IN_PROGRESS = "ANSWER_IN_PROGRESS"  # 회원이 보낸 질문 답변 생성 중 (완료 전 추가 질문 시 409 반환)

    # 7-B 만족도 평가 (2차)
    FEEDBACK_NOT_ALLOWED = "FEEDBACK_NOT_ALLOWED"

    # 7-H 포인트·꽃 상점 (2차)
    POINTS_NOT_ENOUGH = "POINTS_NOT_ENOUGH"  # 409 잔액 < 가격
    ITEM_ALREADY_OWNED = "ITEM_ALREADY_OWNED"  # 409 이미 산 상품·기본 꽃
    ITEM_NOT_AVAILABLE = "ITEM_NOT_AVAILABLE"  # 409 계절 기간 밖·해금 조건 못 채움

    # 7-G 파트너 미복용 알림 (2차, NOTI-006)
    KAKAO_SCOPE_MISSING = "KAKAO_SCOPE_MISSING"  # 422 추가 동의에서 talk_message·friends가 빠짐
    KAKAO_ACCOUNT_MISMATCH = "KAKAO_ACCOUNT_MISMATCH"  # 409 로그인한 회원과 다른 카카오 계정으로 동의
    KAKAO_CONSENT_REQUIRED = "KAKAO_CONSENT_REQUIRED"  # 409 카카오 추가 동의(토큰) 없이 초대
    PARTNER_ALREADY_LINKED = "PARTNER_ALREADY_LINKED"  # 409 이미 연결된 파트너가 있음
    INVITE_EXPIRED = "INVITE_EXPIRED"  # 410 초대 토큰이 없거나 만료·사용됨
    INVITE_SELF = "INVITE_SELF"  # 422 자기 초대 링크를 수락
    NOT_KAKAO_FRIEND = "NOT_KAKAO_FRIEND"  # 409 회원의 카카오톡 친구 목록에 파트너가 없음


class AppError(Exception):
    """API에서 1-1 형식으로 응답할 에러. `extra`는 응답 본문에 그대로 더해집니다(예: `rejoin_available_date`)."""

    def __init__(self, status_code: int, code: ErrorCode, message: str, extra: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.extra = extra or {}


async def app_error_handler(_request: Request, exc: Exception) -> ORJSONResponse:
    assert isinstance(exc, AppError)
    return ORJSONResponse(
        status_code=exc.status_code,
        content={"code": exc.code.value, "message": exc.message, **exc.extra},
    )


# ---- 422 입력 오류 (명세 1-1 VALIDATION_ERROR) ----
VALIDATION_MESSAGE = "입력한 내용을 확인해 주세요"
DEFAULT_FIELD_MESSAGE = "형식이 맞지 않아요"
LOC_PREFIXES = ("body", "query", "path", "header", "cookie")


class UserMessageError(ValueError):
    """DTO 검사에서 회원에게 그대로 보여 줄 사유. 예: `raise UserMessageError("만 14세 이상만 가입할 수 있어요")`

    그냥 `ValueError`(예: 검사 중 `int("abc")` 실패)는 내부 문구라 "형식이 맞지 않아요"로 바꿔 내보냅니다.
    """


# pydantic 에러 종류 → 칸별 문구. 표에 없는 종류는 DEFAULT_FIELD_MESSAGE.
FIELD_MESSAGES: dict[str, str] = {
    "missing": "필수 항목이에요",
    "string_too_short": "{min_length}자 이상 입력해 주세요",
    "string_too_long": "{max_length}자 이하로 입력해 주세요",
    "too_short": "{min_length}개 이상 입력해 주세요",
    "too_long": "{max_length}개 이하로 입력해 주세요",
    "greater_than": "{gt}보다 큰 값을 입력해 주세요",
    "greater_than_equal": "{ge} 이상으로 입력해 주세요",
    "less_than": "{lt}보다 작은 값을 입력해 주세요",
    "less_than_equal": "{le} 이하로 입력해 주세요",
    "enum": "선택할 수 있는 값이 아니에요",
    "literal_error": "선택할 수 있는 값이 아니에요",
    "date_from_datetime_parsing": "날짜 형식이 맞지 않아요",
    "date_parsing": "날짜 형식이 맞지 않아요",
    "date_type": "날짜 형식이 맞지 않아요",
    "int_parsing": "숫자를 입력해 주세요",
    "int_type": "숫자를 입력해 주세요",
    "float_parsing": "숫자를 입력해 주세요",
    "float_type": "숫자를 입력해 주세요",
    "decimal_parsing": "숫자를 입력해 주세요",
    "decimal_max_places": "소수 {decimal_places}자리까지 입력해 주세요",
    "decimal_max_digits": "너무 큰 숫자예요",
    "bool_parsing": "참/거짓 값이 아니에요",
    "json_invalid": "요청 형식이 맞지 않아요",
}


def field_key(loc: tuple[int | str, ...]) -> str:
    """("body", "drugs", 0, "dose_per_time") → "drugs[0].dose_per_time" (목록 순번은 대괄호)."""
    key = ""
    for i, part in enumerate(loc):
        if i == 0 and part in LOC_PREFIXES:
            continue
        if isinstance(part, int):
            key += f"[{part}]"
        else:
            key += f".{part}" if key else str(part)
    return key or "body"


def field_message(error: dict[str, Any]) -> str:
    if error.get("type") == "value_error":
        # raise UserMessageError("문구")로 정한 문구만 그대로 내려줍니다(회원 화면에 그대로 보임).
        # 그 밖의 ValueError는 내부 문구(영어 등)가 보이지 않게 기본 문구로 바꿉니다.
        cause = (error.get("ctx") or {}).get("error")
        return str(cause) if isinstance(cause, UserMessageError) and str(cause) else DEFAULT_FIELD_MESSAGE
    template = FIELD_MESSAGES.get(error.get("type", ""))
    if template is None:
        return DEFAULT_FIELD_MESSAGE
    try:
        return template.format(**(error.get("ctx") or {}))
    except (KeyError, IndexError):
        return DEFAULT_FIELD_MESSAGE


async def validation_error_handler(_request: Request, exc: Exception) -> ORJSONResponse:
    assert isinstance(exc, RequestValidationError)
    fields: dict[str, str] = {}
    for error in exc.errors():
        if error.get("type") == "json_invalid":
            key = "body"  # 깨진 JSON은 loc이 ("body", 글자 위치)라 칸이 아니라 본문 전체 문제로 둡니다
        else:
            key = field_key(tuple(error.get("loc", ())))
        fields.setdefault(key, field_message(error))  # 한 칸에 여러 개면 첫 번째 사유만
    return ORJSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        content={"code": ErrorCode.VALIDATION_ERROR.value, "message": VALIDATION_MESSAGE, "fields": fields},
    )


# ---- 우리가 직접 던지지 않은 에러도 1-1 형식으로 ----
INTERNAL_MESSAGE = "잠시 후 다시 시도해 주세요"

# FastAPI·Starlette가 직접 내는 에러(없는 주소·메서드 틀림) → (code, message). 표에 없는 상태는 INTERNAL_ERROR.
HTTP_ERRORS: dict[int, tuple[ErrorCode, str]] = {
    status.HTTP_404_NOT_FOUND: (ErrorCode.NOT_FOUND, "요청한 주소를 찾을 수 없어요"),
    status.HTTP_405_METHOD_NOT_ALLOWED: (ErrorCode.METHOD_NOT_ALLOWED, "지원하지 않는 요청 방식이에요"),
}


async def http_exception_handler(_request: Request, exc: Exception) -> ORJSONResponse:
    assert isinstance(exc, StarletteHTTPException)
    if exc.status_code == status.HTTP_400_BAD_REQUEST:
        # FastAPI가 요청 본문(multipart 등)을 읽다 실패하면 400 → 깨진 JSON(422)과 같은 모양으로
        return ORJSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content={
                "code": ErrorCode.VALIDATION_ERROR.value,
                "message": VALIDATION_MESSAGE,
                "fields": {"body": FIELD_MESSAGES["json_invalid"]},
            },
        )
    code, message = HTTP_ERRORS.get(exc.status_code, (ErrorCode.INTERNAL_ERROR, INTERNAL_MESSAGE))
    return ORJSONResponse(
        status_code=exc.status_code,
        content={"code": code.value, "message": message},
        headers=exc.headers,  # 405의 Allow 같은 헤더는 그대로
    )


async def unhandled_error_handler(request: Request, exc: Exception) -> ORJSONResponse:
    """예상 못 한 서버 오류. 에러 내용은 응답에 넣지 않고 서버 로그에만 남습니다."""
    tb = traceback.extract_tb(exc.__traceback__) if exc.__traceback__ else []
    frame = tb[-1] if tb else None
    app_frame = next((f for f in reversed(tb) if Path(f.filename).is_relative_to(APP_DIR)), None)
    at = f"{frame.filename}:{frame.lineno}" if frame else "-"
    app_at = f"{app_frame.filename}:{app_frame.lineno}" if app_frame else "-"
    cleaned_path = safe_path(request.url.path)
    logger.error(
        "unhandled server error: %s %s error=%s at=%s app_at=%s",
        request.method,
        cleaned_path,
        type(exc).__name__,
        at,
        app_at,
    )
    state = request.scope.get("state")
    user_id = extract_user_id(state.get("user_id") if isinstance(state, dict) else None)
    schedule_error_log(
        method=request.method,
        path=cleaned_path,
        error_type=type(exc).__name__,
        at=at,
        app_at=app_at,
        user_id=user_id,
    )
    return ORJSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content={"code": ErrorCode.INTERNAL_ERROR.value, "message": INTERNAL_MESSAGE},
    )


def register_exception_handlers(app: FastAPI) -> None:
    app.add_exception_handler(AppError, app_error_handler)
    app.add_exception_handler(RequestValidationError, validation_error_handler)
    app.add_exception_handler(StarletteHTTPException, http_exception_handler)
    app.add_exception_handler(Exception, unhandled_error_handler)
