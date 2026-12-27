"""데모 회원 기능 제한 (REQ-USER-014, 명세 4장 `POST /auth/demo` '데모 회원 기능 제한'). 담당: 설아

막는 기능은 403 `DEMO_NOT_ALLOWED`, 줄이는 기능은 429로 응답합니다. 일반 회원에게는 아무 영향이 없습니다.
`prescription_service`가 이 모듈을 쓰므로, 처방 복사를 하는 `demo_service`와 나눠 순환 import를 피합니다.
"""

from datetime import datetime

from starlette import status
from tortoise.backends.base.client import BaseDBAsyncClient

from app.core import config
from app.core.exceptions import AppError, ErrorCode
from app.core.utils.kst import kst_day_start
from app.models.enums import LlmPurpose, PrescriptionSource, SignupType
from app.models.llm_logs import LlmCallLog
from app.models.prescriptions import Prescription
from app.models.users import User
from app.services.chat_quota import DAILY_CHAT_LIMIT

DEMO_TEMPLATE_KAKAO_ID = "demo_template"  # 데모 원본 회원(app/jobs/demo_template.py)
DEMO_NOT_ALLOWED_MESSAGE = "카카오로 시작하면 쓸 수 있어요"
# 데모 회원이 하루(KST 0시 기준) 직접 입력할 수 있는 처방 수. 샘플 처방(source=ocr)은 세지 않습니다.
DEMO_MANUAL_INPUTS_PER_DAY = 3
# 데모 회원 전체가 하루(KST 0시 기준) 쓸 수 있는 LLM 호출 수(제안값, 명세 4장 '데모 전체 하루 AI 사용량 상한')
DEMO_LLM_CALLS_PER_DAY = 300
# 데모 회원 한 명이 하루 할 수 있는 챗봇 질문 수. 차감 규칙은 일반 회원과 같음(명세 7-6 비고)
DEMO_CHAT_QUESTIONS_PER_DAY = 10


def is_demo_user(user: User) -> bool:
    return user.signup_type == SignupType.DEMO


def _has_daily_limit(user: User) -> bool:
    """하루 한도를 받는 데모 회원인지 봅니다. 원본 회원은 뺍니다(한도가 차도 `--reset`으로 다시 만들 수 있게).

    데모데이 스위치(`DEMO_LIMITS_OFF`)가 켜져 있으면 아무도 받지 않습니다.
    """
    if config.DEMO_LIMITS_OFF:
        return False
    return is_demo_user(user) and user.kakao_id != DEMO_TEMPLATE_KAKAO_ID


def daily_chat_limit(user: User) -> int:
    """챗봇 하루 질문 한도입니다. 데모 회원 10회, 일반 회원 50회(CHAT-006). 데모데이 스위치가 켜져 있으면 데모 회원도 50회."""
    if is_demo_user(user) and not config.DEMO_LIMITS_OFF:
        return DEMO_CHAT_QUESTIONS_PER_DAY
    return DAILY_CHAT_LIMIT


def ensure_not_demo(user: User) -> None:
    """데모에서 막은 기능(사진 업로드, 가이드 다시 만들기)이면 403 `DEMO_NOT_ALLOWED`입니다."""
    if is_demo_user(user):
        raise AppError(status.HTTP_403_FORBIDDEN, ErrorCode.DEMO_NOT_ALLOWED, DEMO_NOT_ALLOWED_MESSAGE)


async def check_demo_manual_limit(conn: BaseDBAsyncClient, user: User, now: datetime) -> None:
    """데모 회원이 오늘 직접 입력을 3번 했으면 429 `RATE_LIMITED`입니다.

    `create_prescription()`이 회원 행을 잠근 뒤에 불러서, 같은 회원의 동시 요청도 하나씩 셉니다.
    """
    if not _has_daily_limit(user):
        return
    count = (
        await Prescription.filter(user_id=user.id, source=PrescriptionSource.MANUAL, created_at__gte=kst_day_start(now))
        .using_db(conn)
        .count()
    )
    if count >= DEMO_MANUAL_INPUTS_PER_DAY:
        raise AppError(
            status.HTTP_429_TOO_MANY_REQUESTS, ErrorCode.RATE_LIMITED, "데모에서는 하루 3번까지 직접 입력할 수 있어요"
        )


async def check_demo_llm_budget(user: User, now: datetime) -> None:
    """데모 회원이 AI를 쓰는 기능(직접 입력·가이드 다시 시도·챗봇 질문)을 부를 때, 오늘 데모 LLM 호출이 상한이면 429 `DEMO_CLOSED`.

    세기와 호출 사이에 잠금이 없어 진행 중인 호출만큼 조금 넘을 수 있습니다(명세 4장).
    """
    if not _has_daily_limit(user):
        return
    # 임베딩은 데모 비용 구분용으로만 기록하고 상한에서는 뺌(질문 하나가 여러 번으로 세어지지 않게)
    used = (
        await LlmCallLog.filter(is_demo=True, created_at__gte=kst_day_start(now))
        .exclude(purpose=LlmPurpose.EMBED)
        .count()
    )
    if used >= DEMO_LLM_CALLS_PER_DAY:
        raise AppError(
            status.HTTP_429_TOO_MANY_REQUESTS,
            ErrorCode.DEMO_CLOSED,
            "오늘 데모 체험이 마감됐어요. 카카오로 시작해 보세요",
        )
