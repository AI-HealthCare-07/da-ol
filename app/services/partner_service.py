"""파트너 미복용 알림: 카카오 추가 동의·초대·수락·끊기 (명세 7-G, REQ-NOTI-006). 담당: 설아"""

from datetime import datetime

from starlette import status
from tortoise.transactions import in_transaction

from app.core.exceptions import VALIDATION_MESSAGE, AppError, ErrorCode
from app.models.enums import ConsentType, PartnerStatus
from app.models.notifications import PartnerLink
from app.models.users import User, UserConsent
from app.services.demo_limits import ensure_not_demo
from app.services.kakao_talk import KakaoApiError, KakaoCodeInvalidError, KakaoTalkClient
from app.services.kakao_token_service import save_member_tokens

REQUIRED_SCOPES = frozenset({"talk_message", "friends"})
KAKAO_FAILED_MESSAGE = "카카오와 연결하지 못했어요. 잠시 후 다시 시도해 주세요"


def kakao_unavailable() -> AppError:
    return AppError(status.HTTP_502_BAD_GATEWAY, ErrorCode.EXTERNAL_API_ERROR, KAKAO_FAILED_MESSAGE)


async def save_kakao_consent(user: User, code: str, kakao: KakaoTalkClient, now: datetime) -> None:
    """추가 동의 인가 코드로 회원 토큰을 저장하고, 잠시 꺼진 연결이 있으면 파트너가 아직 친구인지 보고 다시 켭니다."""
    ensure_not_demo(user)
    try:
        kakao_id, tokens = await kakao.exchange_code(code, now)
    except KakaoCodeInvalidError:
        # KAKAO_AUTH_FAILED(401)는 화면이 토큰 재발급으로 오해하므로 422로 돌려줌(명세 7-G)
        raise AppError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            ErrorCode.VALIDATION_ERROR,
            VALIDATION_MESSAGE,
            extra={"fields": {"code": "카카오 동의를 다시 진행해 주세요"}},
        ) from None
    except KakaoApiError:
        raise kakao_unavailable() from None

    if kakao_id != user.kakao_id:
        raise AppError(
            status.HTTP_409_CONFLICT, ErrorCode.KAKAO_ACCOUNT_MISMATCH, "로그인한 카카오 계정으로 동의해 주세요"
        )
    if not REQUIRED_SCOPES <= tokens.scopes:
        raise AppError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            ErrorCode.KAKAO_SCOPE_MISSING,
            "카카오톡 메시지 전송과 친구 목록 제공에 모두 동의해야 파트너를 초대할 수 있어요",
        )

    async with in_transaction():
        await save_member_tokens(user.id, tokens)
        await UserConsent.update_or_create(
            defaults={"agreed": True}, user_id=user.id, consent_type=ConsentType.KAKAO_MESSAGE
        )

    paused = await PartnerLink.get_or_none(user_id=user.id, status=PartnerStatus.PAUSED).prefetch_related(
        "partner_user"
    )
    if paused is None or paused.partner_user is None:
        return
    try:
        uuid = await kakao.find_friend_uuid(tokens.access_token, paused.partner_user.kakao_id)
    except KakaoApiError:
        return  # 토큰은 저장됐으니 204. 화면은 GET /partner-links/me로 상태를 다시 봄
    if uuid is None:
        return  # 친구가 아니게 됐으면 잠시 꺼짐 그대로
    await PartnerLink.filter(id=paused.id, status=PartnerStatus.PAUSED).update(
        status=PartnerStatus.ACTIVE, paused_reason=None, partner_kakao_uuid=uuid
    )
