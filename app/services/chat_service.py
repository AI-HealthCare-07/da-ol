"""챗봇 대화방·질문 처리(`API` 명세서 `7-5`·`7-6`, `REQ-CHAT-001`·`002`·`004`·`005`, `REQ-VERI-004`)를 수행합니다.

- `create_session(user_id)`: `7-5` 신규 대화방 생성.
- `start_message(...)`: `SSE` 송출 이전 단계. 대화방 조회(`404`)·응답 진행 중 확인(`409`) 후 마스킹된 질문과 `streaming` 답변 레코드를 저장합니다.
  첫 질문이면 대화방 제목(앞 `20`자, `REQ-CHAT-003`)도 저장합니다.
- `stream_answer(...)`: `7-6` 처리 순서 ②~⑧. `(이벤트명, data)`를 순차 반환하고, 라우터에서 `SSE` 형식으로 변환합니다.
- 자해·자살 응급 및 범위 외 질문은 `LLM`을 호출하지 않습니다. 신체 응급은 안내 후 답변을 이어가고, 일일 한도를 초과하면 안내만 보냅니다.
- 응급·범위 외·실패 질문은 일일 사용량에서 제외합니다(`REQ-CHAT-006`).
- 회원 연결 종료 또는 도중 실패 시 `LLM` 스트림을 종료하고, 미완료 답변 레코드를 `failed`로 갱신합니다.
  연결 종료 시 `Starlette`가 태스크를 취소하므로 정리 작업은 취소 보호 구간(`anyio.CancelScope(shield=True)`)에서 실행합니다.
- 근거: 복용 중인 약물은 `drugs` 원문(칸별 앞 `2,000`자, 허가정보 약은 이상반응·상호작용 문단 분리), 생활 지침은 `search_chunks()` 청크 `5`개.
  질문에 이름이 나온 복용 중이 아닌 약물은 상표명 사전(`load_drug_names()`) 줄기나 성분명(`load_ingredient_drugs()`)으로 찾아 `drugs` 원문을 최대 `2`개 추가합니다.
- `sources`: LLM에는 복용 중인 약을 모두 넣고, `sources`에는 질문·답변에 이름이 나온 약만 넣습니다(7-6 ⑧).
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import unicodedata
from collections.abc import AsyncIterator, Callable, Sequence
from contextlib import aclosing
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any

import anyio
from dateutil.relativedelta import relativedelta
from fastapi import status
from tortoise.backends.base.client import BaseDBAsyncClient
from tortoise.expressions import Q
from tortoise.functions import Length
from tortoise.transactions import in_transaction

from app.core import config
from app.core.exceptions import AppError, ErrorCode
from app.core.llm.client import LlmCallFailed, LlmClient
from app.core.llm.embedding import EmbeddingFailed
from app.core.llm.prompts import CHAT_V2, get_prompt_version_id
from app.dtos.users import HealthProfileResponse
from app.models.chats import ChatMessage, ChatSession
from app.models.drugs import Drug
from app.models.enums import (
    ChatMessageStatus,
    ChatMessageType,
    ChatRole,
    ChatVerifyStatus,
    DayType,
    LlmPurpose,
    ScheduleStatus,
)
from app.models.prescriptions import DoseCondition, PrescriptionItem
from app.models.users import HealthProfile, User, UserCondition
from app.services.chat_guard import detect_emergency, detect_out_of_scope
from app.services.chat_quota import exclude_message_from_quota
from app.services.chat_verify import check_full
from app.services.daily_routine import RoutineDay, routine_day, routine_of_day
from app.services.daily_routine_service import load_routines
from app.services.drug_names import MIN_STEM_LEN, drug_name_stems, load_drug_names
from app.services.lifestyle_rules import SECTION_TITLE
from app.services.medication_guide import SOURCE_LABELS, split_side_effects
from app.services.prescription_query import (
    ConditionParts,
    display_drug_name,
    dose_reason,
    earliest_ongoing_start,
    format_condition_summary,
    item_end_date,
    schedule_for,
)
from app.services.rag_keyword import has_guideline_topic
from app.services.rag_search import RagHit, search_chunks
from app.services.text_rules import mask_text, normalize_drug_name

logger = logging.getLogger(__name__)

HISTORY_TURNS = 10  # LLM에 넣는 최근 대화 수(질문·답 1쌍 = 1턴, 명세 7-5)
# 답변 길이 상한(생각 토큰 포함). 1,000에서는 처방 20건 계정 50건 중 16건 max_tokens 실패 (12/21 t3.medium 챗봇 100명 측정)
CHAT_MAX_TOKENS = 2000
GUIDELINE_SEARCH_TIMEOUT_SEC = 2.0  # 생활 지침 검색 대기 상한. 초과 시 약 근거만으로 답변(12/15 결정)
DRUG_TEXT_LIMIT = 2000  # 약 원문 칸마다 넣는 최대 글자 수(토큰 비용)
ASKED_DRUG_LIMIT = 2  # 질문에 나온 복용 중이 아닌 약 최대 수(허가정보 약 1개당 근거 최대 6,000자, 토큰 비용)
ASKED_DRUG_NOTE = "복용 중이 아닌 약"  # 약 정보 근거 제목 표시(LLM이 복용 중인 약과 구분)
ASKED_WORD = re.compile(r"[가-힣a-z0-9\-]+")  # 질문 낱말(띄어쓰기·문장부호 기준)
# 약 이름 뒤에 붙어도 약 이름으로 보는 조사("타이레놀이랑", "애드빌은")
ASKED_JOSA = re.compile(
    r"(이다|다|이야|야|이었어|였어|이네|네|임|이래|래|이거든|거든|"
    r"이랑|랑|하고|과|와|이나|나|이|가|은|는|을|를|도|만|에|의|으로|로|요|이에요|예요|입니다|이라는|라는|이라고|라고|인데|이면|면|까지|처럼|보다)*"
)
# 약 이름 뒤에 붙는 제형("아미오다론정")
ASKED_FORM = r"(?:서방정|정|캡슐)?"
# 숫자 뒤에 붙는 한글 용량 단위(제품명 표기 "200밀리그램", "50마이크로그램")
ASKED_UNIT = r"(?:밀리|마이크로)?그[램람]"
# 약 이름 뒤의 제형·영문·숫자·용량. 단위는 숫자 바로 뒤에서만 허용
ASKED_TAIL = re.compile(rf"^{ASKED_FORM}[a-z0-9\-]*(?:(?<=\d){ASKED_UNIT})?")
# 약 이름 공통 앞부분·성분명과 같은 일상 낱말(실제 질문 점검에서 다른 약이 근거로 들어감)
ASKED_STEM_EXCLUDED = frozenset(
    {"어린이", "오메가", "비타민", "프로틴", "카페인", "니코틴", "포도당", "정제수", "젤라틴"}
)
ANSWER_LOCK_SECONDS = 60  # streaming 답변이 이 시간 안이면 409, 지나면 failed 처리(명세 7-6 비고)
TITLE_LENGTH = 20  # 대화방 제목 글자 수(첫 질문 앞 20자, CHAT-003)
# 시각만 빠지면 LLM이 복용법 요약의 그 끼니 회차를 안내 가능하여 회차 안내를 함께 포함(명세 7-6)
# 약 중단 안내로 읽히지 않게 홈 `meal_skipped` 안내와 같은 약사·의사 확인 포함(명세 4-10, #334 리뷰)
MEAL_SKIPPED_NOTE = "오늘 복용 시각 없음(그 끼니를 먹지 않는 날, 약사·의사에게 복용 시간 확인 필요)"
# 정정 안내 고정 문구(명세 7-6 correction, VERI-007). 걸린 종류와 관계없이 하나
CORRECTION_TEXT = "이 답변에는 처방과 다른 내용이 있을 수 있어요. 약을 바꾸거나 끊기 전에 의사·약사와 상의하세요."

SESSION_NOT_FOUND_MESSAGE = "대화방을 찾을 수 없어요"
ANSWER_IN_PROGRESS_MESSAGE = "앞 질문의 답변이 아직 나오고 있어요"
ERROR_EVENT = {"code": "EXTERNAL_API_ERROR", "message": "답변을 불러오지 못했어요. 다시 보내기를 눌러 주세요"}

# 최근 대화에 넣는 답변 유형(자해·자살 응급, 범위 밖 안내 제외)
HISTORY_TYPES = (ChatMessageType.NORMAL, ChatMessageType.EMERGENCY_PHYSICAL)
# 응급 이벤트 종류 → 답변 행 message_type(답변 행 생성 시 저장, 답변 실패에도 안내 카드 유지)
EMERGENCY_TYPES = {
    "physical": ChatMessageType.EMERGENCY_PHYSICAL,
    "self_harm": ChatMessageType.EMERGENCY_SELF_HARM,
}
# 허가정보 주의사항 중 별도 칸으로 분리하는 문단 제목(앞 2,000자 자르기로 상호작용 누락 방지)
INTERACTION_SECTION = re.compile(r"상호작용")
# 성분명 끝의 염·수화물. 답변은 보통 "암로디핀"처럼 떼고 씀(암로디핀베실산염, 아토르바스타틴칼슘삼수화물)
SALT_SUFFIX = re.compile(
    r"(?:(?:염산|베실산|메실산|캄실산|말레산|푸마르산|숙신산|타르타르산|시트르산|옥살산|황산수소|황산|인산|질산|아세트산|토실산|브롬화수소산)염"
    r"|칼슘|나트륨|칼륨|마그네슘|프로판디올|메독소밀|실렉세틸|(?:일|이|삼|반|세스퀴)?수화물|무수물)$"
)
MIN_INGREDIENT_CORE = 3  # 염을 뗀 성분명이 이보다 짧으면 떼지 않음(탄산칼슘 → 탄산 방지)
# 무기염 성분은 염을 떼지 않음(인산수소칼슘수화물 → 인산수소 방지, #305 리뷰)
INORGANIC_CORE = re.compile(
    r"(?:인산|탄산|황산|질산|염화|수산화|산화|글루콘산|젖산|구연산|시트르산|아세트산|이수소|수소)+"
)


@dataclass(frozen=True)
class CurrentDrug:
    """복용 중인 약 1줄. drug는 공공데이터와 연결되지 않았으면 None."""

    name: str
    ingredient_name: str | None
    summary: str
    dose_times: list[str]
    drug: Drug | None
    meal_skipped: tuple[str, ...] = ()  # 그날 먹지 않는 끼니라 시각이 없는 회차 안내(명세 4-10 meal_skipped)
    unconfirmed_dose_nos: tuple[int, ...] = ()  # 끼니나 복용법을 몰라 시각이 없는 회차 번호(가이드 7-1과 같은 기준)


@dataclass(frozen=True)
class ChatTurn:
    """질문 1번에 저장한 행. SSE 시작 전에 생성합니다."""

    session_id: int
    user_message_id: int
    answer_id: int
    masked_content: str
    emergency: dict[str, str] | None  # 7-6 emergency 이벤트 data(응급 아님: None)
    notice_only: bool = False  # 하루 한도를 넘은 응급 질문. 안내만 송출하고 LLM 미호출


async def create_session(user_id: int) -> ChatSession:
    """7-5 새 대화방을 생성합니다."""
    return await ChatSession.create(user_id=user_id)


def session_title(masked: str) -> str:
    """마스킹된 질문의 줄바꿈·연속 공백을 한 칸으로 축소한 앞 `20`자를 대화방 제목으로 반환합니다(명세 `7-5` 비고)."""
    return " ".join(masked.split())[:TITLE_LENGTH]


def is_emergency(user: User, content: str) -> bool:
    """하루 한도를 넘은 회원에게도 LLM 호출 없이 119·109 안내를 보여 주기 위해 응급 표현이 있는지 확인합니다."""
    return detect_emergency(mask_text(content, user.name)) is not None


async def fail_stale_answers(
    user_id: int, *, now: datetime | None = None, conn: BaseDBAsyncClient | None = None
) -> None:
    """60초가 지난 `streaming` 답변(서버 재시작 등)을 모든 대화방에서 `failed`로 변경하고, 그 질문을 사용량에서 제외합니다(CHAT-006)."""
    expired = (now or datetime.now(config.TIMEZONE)) - timedelta(seconds=ANSWER_LOCK_SECONDS)
    messages = ChatMessage.all().using_db(conn)
    stale = messages.filter(session__user_id=user_id, status=ChatMessageStatus.STREAMING, created_at__lte=expired)
    for answer in await stale.order_by("id"):
        # 아직 streaming일 때만 변경 (늦게 완료된 답변 덮어쓰기 방지)
        updated = await messages.filter(id=answer.id, status=ChatMessageStatus.STREAMING).update(
            status=ChatMessageStatus.FAILED
        )
        question = (
            await messages.filter(session_id=answer.session_id, role=ChatRole.USER, id__lt=answer.id)  # type: ignore[attr-defined]
            .order_by("-id")
            .first()
        )
        if updated and question is not None:
            await exclude_message_from_quota(question.id, conn=conn)


async def start_message(
    session_id: int,
    user: User,
    content: str,
    *,
    is_recommended_question: bool,
    notice_only: bool = False,
    now: datetime | None = None,
) -> ChatTurn:
    """질문을 가려 저장하고 `streaming` 답변 행을 생성합니다(7-6 처리 순서 ①).

    - 없는 대화방·다른 회원의 대화방이면 404 `NOT_FOUND`.
    - 60초 안에 생성된 `streaming` 답변이 있으면 409 `ANSWER_IN_PROGRESS`, 60초가 지난 행은 `failed`로 변경하고 그 질문을 사용량에서 제외.
    - 같은 대화방에 동시에 질문이 들어와도 대화방 행 잠금으로 하나만 통과합니다.
    - 응급 표현은 여기서 한 번만 판단해 답변 행 `message_type`에 저장하고 `ChatTurn`으로 전달합니다.
    """
    current = now or datetime.now(config.TIMEZONE)
    masked = mask_text(content, user.name)
    emergency = detect_emergency(masked)
    async with in_transaction() as conn:
        session = (
            await ChatSession.filter(id=session_id, user_id=user.id, deleted_at__isnull=True)
            .using_db(conn)
            .select_for_update()
            .first()
        )
        if session is None:
            raise AppError(status.HTTP_404_NOT_FOUND, ErrorCode.NOT_FOUND, SESSION_NOT_FOUND_MESSAGE)
        streaming = ChatMessage.filter(session_id=session.id, status=ChatMessageStatus.STREAMING).using_db(conn)
        if await streaming.filter(created_at__gt=current - timedelta(seconds=ANSWER_LOCK_SECONDS)).exists():
            raise AppError(status.HTTP_409_CONFLICT, ErrorCode.ANSWER_IN_PROGRESS, ANSWER_IN_PROGRESS_MESSAGE)
        await fail_stale_answers(user.id, now=current, conn=conn)
        question = await ChatMessage.create(
            session_id=session.id,
            role=ChatRole.USER,
            content=masked,
            is_recommended_question=is_recommended_question,
            using_db=conn,
        )
        answer = await ChatMessage.create(
            session_id=session.id,
            role=ChatRole.ASSISTANT,
            status=ChatMessageStatus.STREAMING,
            message_type=EMERGENCY_TYPES[emergency["type"]] if emergency else ChatMessageType.NORMAL,
            content="",
            using_db=conn,
        )
        if session.title is None:  # 첫 질문만 제목으로 사용(`CHAT-003`)
            session.title = session_title(masked)
        await session.save(using_db=conn, update_fields=["updated_at", "title"])
    return ChatTurn(session.id, question.id, answer.id, masked, emergency, notice_only)


async def stream_answer(
    turn: ChatTurn, user: User, get_llm: Callable[[], LlmClient]
) -> AsyncIterator[tuple[str, dict[str, Any]]]:
    """7-6 이벤트를 순서대로 반환합니다. 도중에 실패하면 `error`를 보내고 `done`은 보내지 않습니다."""
    try:
        async with aclosing(_events(turn, user, get_llm)) as events:
            async for event in events:
                yield event
    except Exception as e:
        if not isinstance(e, LlmCallFailed):  # LlmCallFailed는 client.py에서 기록
            logger.exception("chat answer failed: answer_id=%s", turn.answer_id)
        await _mark_failed(turn)
        yield "error", dict(ERROR_EVENT)
    finally:
        with anyio.CancelScope(shield=True):  # 회원 연결 끊김으로 끝나지 못한 답변
            await _mark_failed(turn)


async def _events(
    turn: ChatTurn, user: User, get_llm: Callable[[], LlmClient]
) -> AsyncIterator[tuple[str, dict[str, Any]]]:
    """7-6 처리 순서 ②~⑧."""
    yield "meta", {"user_message_id": turn.user_message_id, "masked_content": turn.masked_content}

    # ② 응급 표현 (LLM 호출 전)
    message_type = ChatMessageType.NORMAL
    emergency = turn.emergency  # start_message()에서 판단한 결과(답변 행 message_type과 동일)
    if emergency is not None:
        yield "emergency", emergency
        if emergency["type"] == "self_harm":
            await _save_notice(turn, ChatMessageType.EMERGENCY_SELF_HARM, emergency["text"])
            yield "done", {"message_id": turn.answer_id, "show_profile_link": False}
            return
        message_type = ChatMessageType.EMERGENCY_PHYSICAL
        if turn.notice_only:  # 안내 문구는 화면이 카드로 표시하므로 답변 내용은 빈 값으로 저장
            await _save_notice(turn, message_type, "")
            yield "done", {"message_id": turn.answer_id, "show_profile_link": False}
            return

    # ③ 범위 확인 (신체 응급은 안내 후 답변을 이어 가므로 제외)
    today, day = await chat_day(user.id, datetime.now(config.TIMEZONE))
    drugs = await load_current_drugs(user.id, today, day)
    drug_names = [name for d in drugs for name in mention_names(d)]
    asked_stems = await find_asked_stems(turn.masked_content, drug_names)
    out_of_scope = detect_out_of_scope(turn.masked_content, drug_names + asked_stems) if emergency is None else None
    if out_of_scope is not None:
        yield "out_of_scope", out_of_scope
        await _save_notice(turn, ChatMessageType.OUT_OF_SCOPE, out_of_scope["text"])
        yield "done", {"message_id": turn.answer_id, "show_profile_link": False}
        return

    # ④ 근거 검색, 프롬프트 입력
    asked_drugs = await load_asked_drugs(asked_stems)
    hits = await _search_guidelines(turn.masked_content, user.id, asked_stems)
    profile = await load_profile(user, today)
    show_profile_link = profile is None and not await _has_answer(turn)
    messages = await load_history(turn.session_id, before_id=turn.user_message_id)
    # 검사 허용 약·질환: 최근 10턴 대화의 회원 질문·현재 질문 내 언급 항목 한정(이전 답변 내용 제외, LLM이 먼저 언급한 약은 검증 유지)
    asked = "\n".join([m["content"] for m in messages if m["role"] == "user"] + [turn.masked_content])
    content = build_user_content(turn.masked_content, drugs, hits, profile, asked_drugs)
    messages.append({"role": "user", "content": content})

    # ⑤ LLM 답변
    parts: list[str] = []
    chunks = get_llm().stream(  # LlmClient는 LLM 답변 직전에 생성(API 키 누락 시 error 송출)
        purpose=LlmPurpose.CHAT,
        prompt=CHAT_V2,
        messages=messages,
        user_id=user.id,
        max_tokens=CHAT_MAX_TOKENS,
    )
    try:
        async for text in chunks:
            parts.append(text)
            yield "delta", {"text": text}
    finally:
        with anyio.CancelScope(shield=True):  # 연결 끊김으로 취소돼도 Claude 스트림 닫기
            await chunks.aclose()

    # ⑥ 답변 검사 ⑦ 답변 저장, 걸리면 correction ⑧ sources → done
    answer = "".join(parts)
    try:  # 상표명 사전 조회(VERI-007). DB 오류 시 사전 없이 검사, 답변 유지
        brand_names: frozenset[str] | None = await load_drug_names()
    except Exception as e:
        logger.warning("chat drug_names load failed: %s", type(e).__name__)
        brand_names = None
    # 근거로 넣은 복용 중이 아닌 약도 허용 약(근거의 제품명·성분명을 답변에 써도 정정 안 함, #345 리뷰)
    verify_drugs = [{"drug_name": d.name, "ingredient_name": d.ingredient_name} for d in drugs]
    verify_drugs += [{"drug_name": d.item_name, "ingredient_name": d.ingredient_name} for d in asked_drugs]
    check = check_full(
        answer,
        question=asked,
        current_drugs=verify_drugs,
        user_conditions=[c["condition_code"] for c in profile["conditions"]] if profile else None,
        drug_names=brand_names,
    )
    verify_status = to_verify_status(check)
    sources = build_sources(
        evidence_targets(drugs, turn.masked_content),
        hits,
        mentioned_in=f"{turn.masked_content}\n{answer}",
        asked_drugs=asked_drugs,
    )
    # 답변이 아직 streaming일 때만 저장 (60초 경과로 failed 처리된 답변 덮어쓰기 방지)
    saved = await ChatMessage.filter(id=turn.answer_id, status=ChatMessageStatus.STREAMING).update(
        content=answer,
        status=ChatMessageStatus.COMPLETED,
        message_type=message_type,
        check_result=check,
        verify_status=verify_status,
        correction_note=CORRECTION_TEXT if verify_status == ChatVerifyStatus.CORRECTED else None,
        prompt_version_id=await get_prompt_version_id(CHAT_V2),
    )
    if not saved:  # DB의 failed 상태와 같게 error 송출
        yield "error", dict(ERROR_EVENT)
        return
    if message_type == ChatMessageType.EMERGENCY_PHYSICAL:
        await exclude_message_from_quota(turn.user_message_id)
    if check is not None and verify_status == ChatVerifyStatus.CORRECTED:
        yield "correction", {"types": check["types"], "text": CORRECTION_TEXT}
    yield "sources", {"items": sources}
    yield "done", {"message_id": turn.answer_id, "show_profile_link": show_profile_link}


def to_verify_status(check: dict[str, Any] | None) -> ChatVerifyStatus:
    """check_full() 결과를 verify_status로 바꿉니다. 검사 오류(None)는 not_needed (명세 7-6 비고, VERI-007)."""
    if check is None:
        return ChatVerifyStatus.NOT_NEEDED
    return ChatVerifyStatus.PASSED if check["passed"] else ChatVerifyStatus.CORRECTED


async def chat_day(user_id: int, now: datetime) -> tuple[date, RoutineDay]:
    """챗봇의 오늘과 그날 일과(시간표 행 종류)를 반환합니다.

    오늘은 회원 일과의 날짜 경계 기준(`routine_today()`, 명세 4-10)입니다. 사용량 상한(KST 0시, `chat_quota.py`)에는 쓰지 않습니다.
    """
    routines = await load_routines(None, user_id)
    today = routine_day(routines, now)
    return today, routine_of_day(routines, today)


async def load_current_drugs(user_id: int, today: date, day: RoutineDay) -> list[CurrentDrug]:
    """복용 중인 약(명세 5-0: 종료일이 오늘 이후)을 처방 행 순서로 반환합니다. 복용 시각은 `day` 일과 종류의 시간표 행 기준입니다."""
    items = await (
        PrescriptionItem.filter(prescription__user_id=user_id, start_date__gte=earliest_ongoing_start(today))
        .prefetch_related("drug", "conditions__schedules")
        .order_by("id")
    )
    drugs = []
    for item in items:
        if item_end_date(item) < today:
            continue
        conditions = sorted(item.conditions, key=lambda c: c.slot_no)
        parts = [ConditionParts(c.condition_type, c.meal, c.offset_minutes, c.interval_hours) for c in conditions]
        drugs.append(
            CurrentDrug(
                name=display_drug_name(item),
                ingredient_name=item.drug.ingredient_name if item.drug else None,
                summary=format_condition_summary(item.times_per_day, parts),
                dose_times=[t for t in (_dose_time(c, day.day_type) for c in conditions) if t],
                drug=item.drug,
                meal_skipped=tuple(
                    f"{c.slot_no}회차 {MEAL_SKIPPED_NOTE}" for c in conditions if dose_reason(c, day) == "meal_skipped"
                ),
                unconfirmed_dose_nos=tuple(
                    c.slot_no for c in conditions if dose_reason(c, day) not in (None, "meal_skipped")
                ),
            )
        )
    return drugs


def _dose_time(condition: DoseCondition, day_type: DayType) -> str | None:
    """회차의 쓰는 시각(HH:MM) = adjusted_time ?? calculated_time(명세 4-10). 시간표가 확정(ok)이 아니면 None."""
    schedule = schedule_for(condition, day_type)
    if schedule is None or schedule.status != ScheduleStatus.OK or schedule.calculated_time is None:
        return None
    return (schedule.adjusted_time or schedule.calculated_time).strftime("%H:%M")


async def load_profile(user: User, today: date) -> dict[str, Any] | None:
    """건강 프로필(4장 응답 이름) + 나이대. 이름·이메일·생년월일은 넣지 않습니다. 입력 전이면 None."""
    profile = await HealthProfile.get_or_none(user_id=user.id)
    if profile is None:
        return None
    conditions = await UserCondition.filter(user_id=user.id).order_by("id")
    data = HealthProfileResponse.from_models(profile, conditions).model_dump(
        mode="json", exclude={"is_registered", "updated_at"}
    )
    data["age_group"] = age_group(user.birth_date, today)
    return data


def age_group(birth_date: date | None, today: date) -> str | None:
    """만 나이를 10살 단위 나이대로 변환합니다. 예: 67세 → '60대'."""
    if birth_date is None:
        return None
    return f"{relativedelta(today, birth_date).years // 10 * 10}대"


async def load_history(session_id: int, *, before_id: int) -> list[dict[str, str]]:
    """최근 10턴(완료된 일반·신체 응급 답변과 그 질문)을 오래된 순서로 반환합니다."""
    rows = await ChatMessage.filter(session_id=session_id, id__lt=before_id).order_by("-id").limit(HISTORY_TURNS * 4)
    rows.reverse()
    turns = [
        [{"role": "user", "content": question.content}, {"role": "assistant", "content": answer.content}]
        for question, answer in zip(rows, rows[1:], strict=False)
        if question.role == ChatRole.USER
        and answer.role == ChatRole.ASSISTANT
        and answer.status == ChatMessageStatus.COMPLETED
        and answer.message_type in HISTORY_TYPES
        and answer.content  # 한도 초과로 119 안내만 보낸 답변(빈 값) 제외
    ]
    return [message for turn in turns[-HISTORY_TURNS:] for message in turn]


def build_user_content(
    question: str,
    drugs: list[CurrentDrug],
    hits: list[RagHit],
    profile: dict[str, Any] | None,
    asked_drugs: Sequence[Drug] = (),
) -> str:
    """마지막 회원 메시지. 칸 이름은 `chat_v2.md` 입력 칸과 같고, 내용이 없으면 '없음'.

    복용 중인 약의 원문은 질문에 이름이 나온 약만 [약 정보 근거]에 넣고, 나온 약이 없으면 모두 넣습니다(`evidence_targets()`).
    질문에 나온 복용 중이 아닌 약(`asked_drugs`)은 [약 정보 근거]에만 넣고 제목 뒤에 '(복용 중이 아닌 약)'을 붙입니다.
    """
    evidence = [_drug_evidence(drug) for drug in _evidence_drugs(evidence_targets(drugs, question))]
    evidence += [_drug_evidence(drug, note=ASKED_DRUG_NOTE) for drug in asked_drugs]
    sections = {
        "복용 중인 약": "\n".join(_drug_line(d) for d in drugs),
        "약 정보 근거": "\n\n".join(evidence),
        "생활 지침 근거": "\n\n".join(f"{hit.title}\n{hit.content}" for hit in hits),
        "건강 프로필": json.dumps(profile, ensure_ascii=False) if profile else "",
        "질문": question,
    }
    return "\n\n".join(f"[{name}]\n{text or '없음'}" for name, text in sections.items())


def build_sources(
    drugs: list[CurrentDrug], hits: list[RagHit], *, mentioned_in: str, asked_drugs: Sequence[Drug] = ()
) -> list[dict[str, Any]]:
    """`sources` 항목: 근거로 넣은 약 중 `mentioned_in`(질문·답변)에 이름이 나온 약(drug_id) + 생활 지침 문서(rag_document_id, 중복 제외).

    질문에 나온 복용 중이 아닌 약(`asked_drugs`)은 복용 중인 약 뒤에 모두 넣습니다(명세 7-6 ⑧).
    """
    items: list[dict[str, Any]] = [
        {"drug_id": drug.id, "name": f"{SOURCE_LABELS[drug.data_source]}: {drug.item_name}"}
        for drug in [*_evidence_drugs(mentioned_drugs(drugs, mentioned_in)), *asked_drugs]
    ]
    documents: dict[int, str] = {}
    for hit in hits:
        documents.setdefault(hit.rag_document_id, hit.title)
    items += [{"rag_document_id": doc_id, "name": title} for doc_id, title in documents.items()]
    return items


def evidence_targets(drugs: list[CurrentDrug], question: str) -> list[CurrentDrug]:
    """[약 정보 근거]에 원문을 넣을 복용 중인 약. 질문에 이름이 나온 약, 없으면 모두 (명세 7-6 ④).

    이전 질문의 약은 기준에서 제외합니다(앞 질문의 약만 넣으면 "내 약 중에 자몽 조심할 거 있어?" 같은 다음 질문의 근거 누락).
    """
    return mentioned_drugs(drugs, question) or drugs


def mentioned_drugs(drugs: list[CurrentDrug], text: str) -> list[CurrentDrug]:
    """제품명(괄호·용량을 뗀 이름)이나 성분명(염·수화물을 뗀 이름)이 text에 나온 약. 띄어쓰기·대소문자는 무시합니다."""
    compact = re.sub(r"\s+", "", unicodedata.normalize("NFKC", text).lower())
    return [d for d in drugs if any(name in compact for name in mention_names(d))]


def mention_names(drug: CurrentDrug) -> set[str]:
    """약 1개를 가리키는 이름들. 예: 노바스크정5밀리그람(암로디핀베실산염) → {노바스크정, 노바스크, 암로디핀}"""
    products = [drug.name] + ([drug.drug.item_name] if drug.drug else [])
    names = {stem for product in products for stem in drug_name_stems(normalize_drug_name(product))}
    return names | ingredient_cores(drug.ingredient_name)


def ingredient_cores(ingredient_name: str | None) -> set[str]:
    """성분명에서 염·수화물을 뗀 이름들(2글자 이상). 예: "아미오다론염산염" → {아미오다론}"""
    names: set[str] = set()
    for part in re.split(r"[,/·+]", ingredient_name or ""):
        ingredient = normalize_drug_name(part)
        while (
            (core := SALT_SUFFIX.sub("", ingredient)) != ingredient
            and len(core) >= MIN_INGREDIENT_CORE
            and not INORGANIC_CORE.fullmatch(core)
        ):
            ingredient = core
        if len(ingredient) >= 2:
            names.add(ingredient)
    return names


_ingredient_drugs: dict[str, int] | None = None  # 성분명 → 대표 약 drugs.id (프로세스마다 보관)


async def load_ingredient_drugs() -> dict[str, int]:
    """성분명(염을 뗀 이름과 전체 이름, 3글자 이상)별 대표 약 `drugs.id`. 처음 부를 때만 DB를 읽습니다.

    성분이 1개인 먹는 약만 대상이며, 국내 제품 중 이름이 가장 짧은 약을 고릅니다(`load_asked_drugs()`와 같은 기준).
    """
    global _ingredient_drugs
    if not _ingredient_drugs:  # 빈 결과는 보관하지 않음(약 적재 전에 서버가 먼저 뜬 경우)
        rows = (
            await Drug.filter(Q(is_oral=True) | Q(is_oral__isnull=True), ingredient_name__isnull=False)
            .exclude(ingredient_name__contains=",")
            .values_list("id", "item_name", "item_name_norm", "ingredient_name")
        )
        found: dict[str, int] = {}
        for drug_id, _, _, ingredient in sorted(rows, key=lambda r: ("수출용" in r[1], len(r[2]), r[0])):
            for name in ingredient_cores(ingredient) | {normalize_drug_name(ingredient)}:
                if len(name) >= MIN_STEM_LEN:
                    found.setdefault(name, drug_id)
        _ingredient_drugs = found
    return _ingredient_drugs


def clear_ingredient_drugs_cache() -> None:
    """테스트에서 drugs를 바꾼 뒤 다시 읽게 합니다."""
    global _ingredient_drugs
    _ingredient_drugs = None


async def find_asked_stems(question: str, current_names: list[str]) -> list[str]:
    """질문에 나온 복용 중이 아닌 약의 상표명 줄기·성분명(명세 7-6 ③④). 질문에 먼저 나온 순서입니다.

    상표명 사전(`load_drug_names()`, VERI-007과 같은 사전)과 성분명(`load_ingredient_drugs()`)의 3글자 이상 이름을 질문 낱말 맨 앞에서 가장 길게 찾습니다.
    줄기 뒤에는 제형·조사·영문·숫자·용량만 허용("아미오다론정200밀리그램", "타이레놀이랑", "이지엔6"). 낱말 중간("스테로이드"의 "로이드")과
    다른 낱말의 앞부분("프로그램"의 "프로그")은 제외합니다. 2글자 줄기는 보통 낱말과 겹침.
    일상 낱말과 같은 줄기(`ASKED_STEM_EXCLUDED`)와 복용 중인 약 이름과 앞부분이 겹치는 줄기도 제외합니다.
    사전 조회 실패 시 빈 목록(복용 중인 약 근거만으로 답변)을 반환합니다.
    """
    try:
        ingredients = await load_ingredient_drugs()
        names = (await load_drug_names()).union(ingredients)
    except Exception as e:
        logger.warning("chat asked drug names load failed: %s", type(e).__name__)
        return []
    stems: list[str] = []
    for word in ASKED_WORD.findall(unicodedata.normalize("NFKC", question).lower()):
        stem = next(
            (
                word[:n]
                for n in range(len(word), MIN_STEM_LEN - 1, -1)
                if word[:n] in names and ASKED_JOSA.fullmatch(ASKED_TAIL.sub("", word[n:]))
            ),
            None,
        )
        if stem is None or stem in ASKED_STEM_EXCLUDED or stem in stems:
            continue
        if stem not in ingredients and any(name.startswith(stem) for name in ingredients):
            continue  # 성분명 앞부분만으로는 약 특정 불가("아세트" → 트라마돌이 든 아세트라셋정 선택 방지)
        if any(stem.startswith(name) or name.startswith(stem) for name in current_names):
            continue
        stems.append(stem)
    return stems


async def load_asked_drugs(stems: list[str]) -> list[Drug]:
    """줄기마다 이름이 가장 짧은 먹는 약 `drugs` 1개(같은 상표 제품 중 대표), 최대 `ASKED_DRUG_LIMIT`개.

    `is_oral`이 False인 약(주사·크림 등)은 제외하고, 모르는 값(NULL)은 포함합니다(처방 저장과 같은 기준).
    이름에 '수출용'이 든 제품은 같은 줄기의 국내 제품이 없을 때만 고릅니다.
    줄기로 시작하는 제품이 없으면 성분명으로 찾습니다("아미오다론" → 코다론정).
    상품명을 먼저 찾고, 이미 고른 약의 성분명은 건너뜁니다("타이레놀(아세트아미노펜)" → 타이레놀 1개).
    """
    asked: dict[int, Drug] = {}
    if not stems:
        return []
    ingredients = await load_ingredient_drugs()
    for stem in sorted(stems, key=lambda s: s in ingredients):
        if len(asked) >= ASKED_DRUG_LIMIT:
            break
        if any(ingredient_cores(stem) & ingredient_cores(d.ingredient_name) for d in asked.values()):
            continue
        oral = Drug.filter(Q(is_oral=True) | Q(is_oral__isnull=True), item_name_norm__startswith=stem)
        drug: Drug | None = None
        for query in (oral.exclude(item_name__contains="수출용"), oral):  # 국내 제품 먼저, 없으면 수출용 포함
            drug = await query.annotate(name_length=Length("item_name_norm")).order_by("name_length", "id").first()
            if drug is not None:
                break
        if drug is None and (drug_id := ingredients.get(stem)) is not None:
            drug = await Drug.get_or_none(id=drug_id)
        if drug is not None:
            asked.setdefault(drug.id, drug)
    return list(asked.values())


def _drug_line(drug: CurrentDrug) -> str:
    parts = [drug.name]
    if drug.ingredient_name:
        parts.append(f"성분명 {drug.ingredient_name}")
    parts.append(drug.summary)
    if drug.dose_times:
        parts.append(f"오늘 복용 시각 {', '.join(drug.dose_times)}")
    if drug.unconfirmed_dose_nos:  # 번호가 없으면 LLM이 어느 회차를 모르는지 구분 불가(명세 7-6, #369 리뷰)
        parts.append(f"{'·'.join(map(str, drug.unconfirmed_dose_nos))}회차 복용 시간 확인 필요")
    parts.extend(drug.meal_skipped)
    return "- " + " / ".join(parts)


def _evidence_drugs(drugs: list[CurrentDrug]) -> list[Drug]:
    """공공데이터와 연결된 약(같은 약은 한 번)."""
    unique: dict[int, Drug] = {}
    for current in drugs:
        if current.drug is not None:
            unique.setdefault(current.drug.id, current.drug)
    return list(unique.values())


def _drug_evidence(drug: Drug, *, note: str | None = None) -> str:
    """약 1개의 근거 원문. 허가정보 약은 약 상세(C-2)와 같은 규칙으로 이상반응을 부작용 칸으로 옮기고, 상호작용 문단을 별도 칸으로 나눕니다.

    note가 있으면 제목 뒤 괄호에 붙입니다(예: '## 타이레놀정500밀리그람(아세트아미노펜) (복용 중이 아닌 약)').
    이때 사용법은 제외합니다. 용량·횟수 숫자를 안내하지 않는 기준인데, LLM이 사용법 원문의 숫자를 답변에 쓴 사례 확인(12/29 로컬).
    """
    caution, side = split_side_effects(drug.data_source, drug.precautions, drug.side_effects)
    interaction, caution = _split_interaction(caution)
    sections = (
        ("성분명", drug.ingredient_name),
        ("효능", drug.efficacy),
        ("사용법", None if note else drug.usage_text),
        ("주의사항", caution),
        ("상호작용", interaction),
        ("부작용", side),
    )
    lines = [f"## {drug.item_name}" + (f" ({note})" if note else "")]
    for label, text in sections:
        if text:
            lines.append(f"{label}: {text[:DRUG_TEXT_LIMIT]}")
    return "\n".join(lines)


def _split_interaction(text: str) -> tuple[str, str]:
    """(상호작용 문단, 나머지 주의사항)을 반환합니다. 문단 제목이 없는 e약은요 글은 모두 나머지에 남습니다."""
    interaction: list[str] = []
    rest: list[str] = []
    current = rest
    for line in text.splitlines():
        title = SECTION_TITLE.match(line.strip())
        if title:
            current = interaction if INTERACTION_SECTION.search(title.group(1)) else rest
        current.append(line)
    return "\n".join(interaction), "\n".join(rest)


async def _search_guidelines(question: str, user_id: int, asked_stems: Sequence[str] = ()) -> list[RagHit]:
    """생활 지침 조각 검색. 찾을 주제가 없는 질문, 검색 실패, 2초 초과 시 약 근거만으로 답하도록 빈 목록을 반환합니다.

    질문에 나온 복용 중이 아닌 약 이름(`asked_stems`)은 "약"으로 바꿔 주제를 확인합니다("코다론 처방 받았어" → "약 처방 받았어").
    """
    try:
        topic = unicodedata.normalize("NFKC", question).lower()
        for stem in asked_stems:
            topic = re.sub(rf"{re.escape(stem)}{ASKED_FORM}(?:\s*\d[\d.,/]*\s*(?:mg|{ASKED_UNIT}))?", "약", topic)
        if not has_guideline_topic(topic, asked_drug=bool(asked_stems)):  # 관련 없는 문서의 출처 표시 방지
            return []
        async with asyncio.timeout(GUIDELINE_SEARCH_TIMEOUT_SEC):
            return await search_chunks(question, user_id=user_id)
    except TimeoutError:
        logger.warning("chat guideline search timed out")
        return []
    except EmbeddingFailed as e:
        logger.warning("chat guideline search failed: %s", e)
        return []
    except Exception as e:  # 조각 조회 DB 오류
        logger.warning("chat guideline search failed: error=%s", type(e).__name__)
        return []


async def _has_answer(turn: ChatTurn) -> bool:
    """이 대화방에 완료된 일반·신체 응급 답변이 이미 있는지(`show_profile_link`는 처음 한 번만)."""
    return (
        await ChatMessage.filter(
            session_id=turn.session_id,
            role=ChatRole.ASSISTANT,
            status=ChatMessageStatus.COMPLETED,
            message_type__in=HISTORY_TYPES,
            id__lt=turn.answer_id,
        )
        .exclude(content="")  # 한도 초과로 119 안내만 보낸 답변 제외
        .exists()
    )


async def _save_notice(turn: ChatTurn, message_type: ChatMessageType, text: str) -> None:
    """LLM 없이 끝난 답변(자해·자살 응급, 범위 밖, 한도를 넘은 신체 응급)을 저장하고, 질문을 사용량에서 제외합니다. 아직 `streaming`인 답변만 변경합니다."""
    updated = await ChatMessage.filter(id=turn.answer_id, status=ChatMessageStatus.STREAMING).update(
        content=text, status=ChatMessageStatus.COMPLETED, message_type=message_type
    )
    if updated:
        await exclude_message_from_quota(turn.user_message_id)


async def _mark_failed(turn: ChatTurn) -> None:
    """답변이 아직 `streaming`이면 `failed`로 변경하고 질문을 사용량에서 제외합니다. 이미 끝난 답변은 그대로 유지합니다."""
    updated = await ChatMessage.filter(id=turn.answer_id, status=ChatMessageStatus.STREAMING).update(
        status=ChatMessageStatus.FAILED
    )
    if updated:
        await exclude_message_from_quota(turn.user_message_id)
