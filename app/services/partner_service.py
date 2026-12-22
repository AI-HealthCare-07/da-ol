"""파트너 미복용 알림: 카카오 추가 동의·초대·수락·끊기 (명세 7-G, REQ-NOTI-006). 담당: 설아"""

import secrets
from datetime import datetime, timedelta

from starlette import status
from tortoise.expressions import Q
from tortoise.transactions import in_transaction

from app.core import config
from app.core.exceptions import VALIDATION_MESSAGE, AppError, ErrorCode
from app.dtos.partner import (
    PartnerAcceptRequest,
    PartnerAcceptResponse,
    PartnerInvitePreviewResponse,
    PartnerInviteResponse,
    PartnerLinkAsMember,
    PartnerLinkAsPartner,
    PartnerLinksResponse,
)
from app.models.enums import ConsentType, PartnerStatus, SignupType
from app.models.notifications import PartnerLink
from app.models.users import User, UserConsent
from app.services.demo_limits import ensure_not_demo
from app.services.kakao_talk import (
    KakaoApiError,
    KakaoCodeInvalidError,
    KakaoScopeMissingError,
    KakaoTalkClient,
    KakaoTokenInvalidError,
)
from app.services.kakao_token_service import KakaoTokenUnavailableError, member_access_token, save_member_tokens

REQUIRED_SCOPES = frozenset({"talk_message", "friends"})
KAKAO_FAILED_MESSAGE = "카카오와 연결하지 못했어요. 잠시 후 다시 시도해 주세요"
INVITE_VALID_FOR = timedelta(hours=24)  # 11/20 결정
OPEN_STATUSES = (PartnerStatus.INVITED, PartnerStatus.ACTIVE, PartnerStatus.PAUSED)
LINKED_STATUSES = (PartnerStatus.ACTIVE, PartnerStatus.PAUSED)
INVITE_EXPIRED_MESSAGE = "초대가 만료되었어요. 다시 초대를 요청해 주세요"
AGREE_REQUIRED_MESSAGE = "동의해야 파트너로 연결할 수 있어요"


def kakao_unavailable() -> AppError:
    return AppError(status.HTTP_502_BAD_GATEWAY, ErrorCode.EXTERNAL_API_ERROR, KAKAO_FAILED_MESSAGE)


def invite_expired() -> AppError:
    return AppError(status.HTTP_410_GONE, ErrorCode.INVITE_EXPIRED, INVITE_EXPIRED_MESSAGE)


def validation_error(fields: dict[str, str]) -> AppError:
    return AppError(
        status.HTTP_422_UNPROCESSABLE_CONTENT, ErrorCode.VALIDATION_ERROR, VALIDATION_MESSAGE, extra={"fields": fields}
    )


def invite_url(token: str) -> str:
    return f"{config.FRONTEND_BASE_URL.rstrip('/')}/partner/invite/{token}"


async def agree(user_id: int, *consent_types: ConsentType) -> None:
    for consent_type in consent_types:
        await UserConsent.update_or_create(defaults={"agreed": True}, user_id=user_id, consent_type=consent_type)


async def save_kakao_consent(user: User, code: str, kakao: KakaoTalkClient, now: datetime) -> None:
    """추가 동의 인가 코드로 회원 토큰을 저장하고, 잠시 꺼진 연결이 있으면 파트너가 아직 친구인지 보고 다시 켭니다."""
    ensure_not_demo(user)
    try:
        kakao_id, tokens = await kakao.exchange_code(code, now)
    except KakaoCodeInvalidError:
        # KAKAO_AUTH_FAILED(401)는 화면이 토큰 재발급으로 오해하므로 422로 돌려줌(명세 7-G)
        raise validation_error({"code": "카카오 동의를 다시 진행해 주세요"}) from None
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
        await agree(user.id, ConsentType.KAKAO_MESSAGE)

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


async def create_invite(user: User, agree_partner_share: bool, now: datetime) -> PartnerInviteResponse:
    """24시간 초대 링크를 만듭니다. 초대 중인 행이 있으면 새 행 없이 토큰·만료만 바꿉니다(옛 링크는 바로 못 씀)."""
    ensure_not_demo(user)
    if not agree_partner_share:
        raise validation_error({"agree_partner_share": "동의해야 파트너를 초대할 수 있어요"})
    token, expires_at = secrets.token_hex(16), now + INVITE_VALID_FOR
    async with in_transaction() as conn:
        # 회원 행을 잠가 같은 회원의 동시 초대가 열린 연결 1개 규칙(부분 unique)에 부딪히지 않게 함
        member = await User.select_for_update().using_db(conn).get(id=user.id)
        if not member.kakao_access_token:
            raise AppError(status.HTTP_409_CONFLICT, ErrorCode.KAKAO_CONSENT_REQUIRED, "카카오 추가 동의가 필요해요")
        link = await PartnerLink.filter(user_id=user.id, status__in=OPEN_STATUSES).using_db(conn).first()
        if link is not None and link.status in LINKED_STATUSES:
            raise AppError(
                status.HTTP_409_CONFLICT,
                ErrorCode.PARTNER_ALREADY_LINKED,
                "이미 연결된 파트너가 있어요. 연결을 끊은 뒤 다시 초대해 주세요",
            )
        if link is None:
            link = await PartnerLink.create(
                user_id=user.id, invite_token=token, invite_expires_at=expires_at, using_db=conn
            )
        else:
            await PartnerLink.filter(id=link.id).using_db(conn).update(invite_token=token, invite_expires_at=expires_at)
        await agree(user.id, ConsentType.PARTNER_SHARE)
    return PartnerInviteResponse(partner_link_id=link.id, invite_url=invite_url(token), invite_expires_at=expires_at)


async def open_invite(token: str, now: datetime) -> PartnerLink:
    """쓸 수 있는 초대(invited, 만료 전). 없으면 410."""
    link = await PartnerLink.get_or_none(invite_token=token, status=PartnerStatus.INVITED).prefetch_related("user")
    if link is None or link.invite_expires_at is None or link.invite_expires_at <= now:
        raise invite_expired()
    return link


async def preview_invite(token: str, now: datetime) -> PartnerInvitePreviewResponse:
    link = await open_invite(token, now)
    return PartnerInvitePreviewResponse(member_nickname=link.user.nickname, invite_expires_at=link.invite_expires_at)


async def accept_invite(
    partner: User, token: str, body: PartnerAcceptRequest, kakao: KakaoTalkClient, now: datetime
) -> PartnerAcceptResponse:
    """파트너가 초대를 수락합니다. 회원 토큰으로 친구 목록을 불러 파트너 uuid를 찾은 뒤 연결합니다.

    카카오를 부르는 동안 행을 잠그지 않으려고, 먼저 확인·카카오 호출을 하고 잠근 뒤 초대가 그대로인지 다시 봅니다.
    """
    missing = {
        name: AGREE_REQUIRED_MESSAGE
        for name in ("agree_terms", "agree_privacy", "agree_partner_receive")
        if not getattr(body, name)
    }
    if missing:
        raise validation_error(missing)
    link = await open_invite(token, now)
    if link.user_id == partner.id:
        raise AppError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            ErrorCode.INVITE_SELF,
            "내가 만든 초대 링크예요. 파트너에게 보내 주세요",
        )
    ensure_not_demo(partner)

    try:
        access_token = await member_access_token(link.user_id, kakao, now)
        uuid = await kakao.find_friend_uuid(access_token, partner.kakao_id)
    except (KakaoTokenUnavailableError, KakaoTokenInvalidError, KakaoScopeMissingError):
        raise AppError(
            status.HTTP_409_CONFLICT, ErrorCode.KAKAO_CONSENT_REQUIRED, "초대한 분께 다시 초대를 요청해 주세요"
        ) from None
    except KakaoApiError:
        raise kakao_unavailable() from None
    if uuid is None:
        raise AppError(
            status.HTTP_409_CONFLICT, ErrorCode.NOT_KAKAO_FRIEND, "카카오톡 친구여야 파트너로 연결할 수 있어요"
        )

    async with in_transaction() as conn:
        locked = await PartnerLink.select_for_update().using_db(conn).get_or_none(id=link.id)
        if locked is None or locked.status != PartnerStatus.INVITED or locked.invite_token != token:
            raise invite_expired()  # 그사이 다른 사람이 수락했거나 회원이 초대를 새로 만들었거나 취소함
        await (
            PartnerLink.filter(id=link.id)
            .using_db(conn)
            .update(
                status=PartnerStatus.ACTIVE,
                partner_user_id=partner.id,
                partner_kakao_uuid=uuid,
                accepted_at=now,
                invite_token=None,
            )
        )
        await agree(partner.id, ConsentType.TERMS, ConsentType.PRIVACY, ConsentType.PARTNER_RECEIVE)
        if partner.signup_type == SignupType.GENERAL and not partner.is_profile_completed:
            # 링크로 처음 들어온 새 회원만 파트너 간단 가입으로. 이미 일반 회원이면 그대로(USER-002)
            await User.filter(id=partner.id).using_db(conn).update(signup_type=SignupType.PARTNER)
    return PartnerAcceptResponse(partner_link_id=link.id, member_nickname=link.user.nickname)


async def get_my_links(user: User, now: datetime) -> PartnerLinksResponse:
    """회원 쪽 열린 연결(만료된 초대는 없음으로)과 내가 파트너인 연결, 카카오 추가 동의 여부."""
    own = await PartnerLink.get_or_none(user_id=user.id, status__in=OPEN_STATUSES).prefetch_related("partner_user")
    as_member = None
    expired_invite = (
        own is not None
        and own.status == PartnerStatus.INVITED
        and (own.invite_expires_at is None or own.invite_expires_at <= now)
    )
    if own is not None and not expired_invite:
        invited = own.status == PartnerStatus.INVITED
        as_member = PartnerLinkAsMember(
            partner_link_id=own.id,
            status=own.status,
            partner_nickname=own.partner_user.nickname if own.partner_user else None,
            invite_url=invite_url(own.invite_token) if invited and own.invite_token else None,
            invite_expires_at=own.invite_expires_at if invited else None,
            paused_reason=own.paused_reason if own.status == PartnerStatus.PAUSED else None,
        )
    caring = await PartnerLink.filter(partner_user_id=user.id, status__in=LINKED_STATUSES).prefetch_related("user")
    return PartnerLinksResponse(
        as_member=as_member,
        as_partner=[
            PartnerLinkAsPartner(partner_link_id=link.id, member_nickname=link.user.nickname) for link in caring
        ],
        kakao_consented=bool(user.kakao_access_token),
    )


async def end_link(user: User, partner_link_id: int, now: datetime) -> None:
    """회원·파트너 누구든 연결을 끊습니다(초대 중이면 취소). 내 연결이 아니거나 이미 끊겼으면 404."""
    updated = await PartnerLink.filter(
        Q(user_id=user.id) | Q(partner_user_id=user.id), id=partner_link_id, status__in=OPEN_STATUSES
    ).update(status=PartnerStatus.ENDED, ended_at=now, ended_by_id=user.id, invite_token=None)
    if not updated:
        raise AppError(status.HTTP_404_NOT_FOUND, ErrorCode.NOT_FOUND, "연결을 찾을 수 없어요")
