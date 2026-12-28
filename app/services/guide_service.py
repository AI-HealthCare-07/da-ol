"""가이드 생성 시작·실행 (API 명세서 7-7, GUIDE-001·002·007).

- start_guide_generation(): create_prescription()(민정)이 처방 저장 마지막에 부릅니다.
  같은 트랜잭션에서 guides 2행(복약·생활습관)을 '만드는 중'으로 만들고, 실제 생성은 응답을 보낸 뒤 백그라운드에서 합니다.
- run_guide_generation(): 가이드 하나를 실제로 만드는 작업입니다. 7-2 [다시 시도]도 이 함수를 다시 부릅니다.
  복약 가이드와 생활습관 가이드는 본문을 만드는 단계만 다르고, 시간 제한·검증·상태 변경은 같은 흐름을 씁니다.
  같은 입력으로 다 만든 복약 가이드가 있으면 LLM을 부르지 않고 그 내용을 다시 씁니다(NFR-013, `guide_cache.py`).
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from functools import lru_cache
from typing import Any

from dateutil.relativedelta import relativedelta
from fastapi import BackgroundTasks
from tortoise.backends.base.client import BaseDBAsyncClient

from app.core import config
from app.core.llm.client import get_llm_client
from app.core.llm.prompts import PromptNotRegistered, PromptRef, get_prompt_version_id, prompt_model
from app.core.queue import enqueue_guide
from app.dtos.prescription import ConfirmedDrug, ConfirmedPrescription
from app.models.drugs import Drug
from app.models.enums import AttemptType, GuideStatus, GuideType
from app.models.guides import Guide
from app.models.prescriptions import Prescription
from app.models.users import HealthProfile, User, UserCondition
from app.services.drug_names import load_drug_names
from app.services.guide_attempt import record_guide_attempt
from app.services.guide_cache import find_cached_content, guide_input_hash, reuse_content
from app.services.guide_evidence import check_evidence
from app.services.guide_verify import VerifyError, verify_guide
from app.services.lifestyle_guide import (
    LIFESTYLE_PROMPT,
    LifestyleDrug,
    LifestyleWriter,
    apply_lifestyle_fallbacks,
    apply_llm_text,
    build_cards,
)
from app.services.lifestyle_guide import build_content as build_lifestyle_content
from app.services.lifestyle_rules import LifestyleProfile, topics_for
from app.services.log_store import save_job_error
from app.services.medication_guide import (
    MEDICATION_PROMPT,
    MedicationDrug,
    MedicationWriter,
    apply_fallbacks,
    build_content,
)

logger = logging.getLogger(__name__)

# 7-1 비고 5분 규칙. '만드는 중'인데 updated_at에서 이만큼 지나면 실패로 봅니다(7-1 조회·홈이 같이 씀)
# 회원을 기다리게 하는 기준이 아니라 워커가 멈춘 것을 알아내는 안전장치라 길게 둠. LLM 오류는 기다리지 않고 바로 failed (5주차 멘토링)
GUIDE_TIMEOUT = timedelta(minutes=5)
IN_PROGRESS_STATUSES = (GuideStatus.GENERATING, GuideStatus.VERIFYING)


async def _unmarked(content: dict[str, Any]) -> dict[str, Any]:
    """표시를 붙이지 않는 기본값(생활습관 가이드)."""
    return content


@dataclass(frozen=True)
class WrittenGuide:
    """생성한 가이드 본문과 검증·대체 단계에서 쓰는 값."""

    content: dict[str, Any]
    prescription: ConfirmedPrescription
    replace: Callable[[dict[str, Any], dict[str, str]], dict[str, Any]]  # 검증에 걸린 항목 대체 함수 (7-1 비고 표)
    user_conditions: list[str] | None = None  # 회원 기저질환 코드 (VERI-004 ⓒ, 생활습관만 사용)
    mark: Callable[[dict[str, Any]], Awaitable[dict[str, Any]]] = (
        _unmarked  # 통과 문장 표시 (복약만 check_evidence, VERI-003·006)
    )


def is_guide_timed_out(status: GuideStatus, updated_at: datetime, now: datetime | None = None) -> bool:
    """만드는 중(generating·verifying)인데 updated_at에서 5분이 넘게 지났으면 True. 판단만 하고 상태는 failed로 변경되지 않습니다."""
    now = now or datetime.now(config.TIMEZONE)
    return status in IN_PROGRESS_STATUSES and now - updated_at > GUIDE_TIMEOUT


async def start_guide_generation(
    db: BaseDBAsyncClient, prescription_id: int, background_tasks: BackgroundTasks
) -> dict[str, int]:
    """복약·생활습관 가이드 행을 만들고 생성 작업을 등록합니다. 커밋은 부른 쪽 API가 합니다.

    반환: {"medication": guide_id, "lifestyle": guide_id}
    """
    prescription = await Prescription.get(id=prescription_id, using_db=db)
    guide_ids: dict[str, int] = {}
    for guide_type in (GuideType.MEDICATION, GuideType.LIFESTYLE):
        guide = await Guide.create(
            user_id=prescription.user_id,
            prescription_id=prescription_id,
            guide_type=guide_type,
            status=GuideStatus.GENERATING,
            using_db=db,
        )
        guide_ids[guide_type.value] = guide.id
        # 응답을 보낸 뒤(트랜잭션 커밋 뒤) 큐에 넣어서, 워커가 가이드 행을 확실히 읽을 수 있어요(NFR-002, app/worker.py).
        background_tasks.add_task(enqueue_guide, guide.id)
    return guide_ids


@lru_cache(maxsize=1)
def _medication_writer() -> MedicationWriter:
    """복약 가이드 작성기를 앱 전체에서 하나만 생성합니다. LlmClient는 처방 인식과 동일한 인스턴스를 사용합니다(ARCHITECTURE D7). API 키가 없으면 `ValueError`를 발생시킵니다."""
    return MedicationWriter(get_llm_client())


@lru_cache(maxsize=1)
def _lifestyle_writer() -> LifestyleWriter:
    """생활습관 가이드 작성기를 앱 전체에서 하나만 생성합니다. LlmClient는 복약 가이드와 동일한 인스턴스를 사용합니다."""
    return LifestyleWriter(get_llm_client())


async def _prompt_version_id(prompt: PromptRef) -> int | None:
    """`guides.prompt_version_id`·`guide_attempts.prompt_version_id`에 저장할 값입니다(평가를 프롬프트 버전별로 집계, 7-B·VERI-006).

    등록 전이면 None. `get_prompt_version_id()`의 캐시를 씁니다.
    """
    try:
        return await get_prompt_version_id(prompt)
    except PromptNotRegistered:
        return None


async def _change_status(guide_id: int, before: GuideStatus, after: GuideStatus, **values: Any) -> bool:
    """before 상태인 행만 after로 바꿉니다. 바뀐 행이 없으면 False(행이 없거나 이미 다른 상태)."""
    # updated_at 직접 입력 (update()는 자동으로 채우지 않음, 7-1 5분 규칙·7-2 재시도가 이 값 확인)
    updated = await Guide.filter(id=guide_id, status=before).update(
        status=after, updated_at=datetime.now(config.TIMEZONE), **values
    )
    return bool(updated)


async def _medication_drug(drug: ConfirmedDrug) -> MedicationDrug:
    """확정 처방의 약 하나를 MedicationDrug로 바꿉니다. 공공데이터와 이어진 약은 drugs 행에서 원문을 읽습니다."""
    row = await Drug.get_or_none(id=drug["drug_id"]) if drug["drug_id"] else None
    if row is None:
        return MedicationDrug(
            prescription_item_id=drug["prescription_item_id"], drug_name=drug["drug_name"], has_public_data=False
        )
    return MedicationDrug(
        prescription_item_id=drug["prescription_item_id"],
        drug_name=drug["drug_name"],
        has_public_data=True,
        drug_id=row.id,
        data_source=row.data_source,
        data_fetched_at=row.data_fetched_at,
        precautions=row.precautions,
        side_effects=row.side_effects,
    )


async def _write_medication(
    guide: Guide, writer: MedicationWriter | None, *, use_cache: bool, drug_names: frozenset[str]
) -> WrittenGuide:
    """확정 처방의 의약품 정보를 바탕으로 복약 가이드 본문을 생성합니다(명세 7-7 처리 순서 2~4). 처방이 없으면 `PrescriptionNotFoundError`를 발생시킵니다."""
    # 순환 참조 방지를 위해 함수 내부에서 import(`prescription_query`가 이 모듈의 `is_guide_timed_out()`을 참조)
    from app.services.prescription_query import get_confirmed_prescription

    prescription = await get_confirmed_prescription(guide.prescription_id)  # type: ignore[attr-defined]
    drugs = [await _medication_drug(drug) for drug in prescription["drugs"]]
    # 캐시 키는 적중 여부와 상관없이 저장 (다음 가이드가 이 행을 찾을 수 있게, NFR-013)
    input_hash = guide_input_hash(drugs, prompt=MEDICATION_PROMPT, model=prompt_model(MEDICATION_PROMPT))
    # 캐시 키에 프롬프트 버전이 들어 있어, 캐시를 다시 쓴 가이드도 같은 버전으로 저장 (#260 리뷰)
    await Guide.filter(id=guide.id).update(
        input_hash=input_hash, prompt_version_id=await _prompt_version_id(MEDICATION_PROMPT)
    )
    cached = await find_cached_content(input_hash, exclude_guide_id=guide.id) if use_cache else None
    reused = _reuse_cached(guide.id, cached, prescription, drugs, drug_names) if cached is not None else None
    if reused is not None:
        content = reused
    else:
        logger.info("guide cache miss: guide_id=%s", guide.id)
        # 작성기는 캐시가 안 걸릴 때만 만듦 (API 키가 없어도 적중이면 완성)
        llm_text = await (writer or _medication_writer()).write(drugs, user_id=guide.user_id)  # type: ignore[attr-defined]
        content = build_content(drugs, llm_text)
    return WrittenGuide(
        content=content,
        prescription=prescription,
        replace=lambda content, item_checks: apply_fallbacks(content, drugs, item_checks),
        mark=lambda content: check_evidence(content, drugs, user_id=guide.user_id),
    )


def _reuse_cached(
    guide_id: int,
    cached: tuple[int, dict[str, Any]],
    prescription: ConfirmedPrescription,
    drugs: list[MedicationDrug],
    drug_names: frozenset[str],
) -> dict[str, Any] | None:
    """저장된 가이드 내용을 지금 처방에 맞게 옮겨 씁니다(NFR-013).

    지금 처방·상표명 사전으로 미리 검증해 실패 사유가 하나라도 있으면(예: 캐시 저장 뒤 검증 규칙이 바뀐 경우) 버리고 None을 돌려줍니다.
    그러면 LLM으로 새로 만듭니다. 버리지 않으면 [다시 시도]도 같은 내용을 다시 써서 계속 실패합니다.
    """
    source_id, content = cached
    try:
        candidate = reuse_content(content, drugs)
        result = verify_guide(candidate, prescription, guide_id=guide_id, kind="medication", drug_names=drug_names)
    except Exception as e:  # 옮겨 쓰기·검증 오류는 캐시만 포기하고 새로 만듦
        logger.warning(
            "guide cache rejected: guide_id=%s source_guide_id=%s error=%s", guide_id, source_id, type(e).__name__
        )
        return None
    if result["fail_reasons"]:
        types = sorted({r["type"] for r in result["fail_reasons"]})
        logger.info("guide cache rejected: guide_id=%s source_guide_id=%s types=%s", guide_id, source_id, types)
        return None
    logger.info("guide cache hit: guide_id=%s source_guide_id=%s", guide_id, source_id)
    return candidate


async def _lifestyle_profile(user_id: int) -> LifestyleProfile | None:
    """회원의 건강 프로필을 주제 고르기용 값으로 바꿉니다. `health_profiles` 행이 없으면 None(공통 주제만, 명세 7-1 `topics`)."""
    profile = await HealthProfile.get_or_none(user_id=user_id)
    if profile is None:
        return None
    user = await User.get(id=user_id)
    conditions = await UserCondition.filter(user_id=user_id)
    today = datetime.now(config.TIMEZONE).date()
    return LifestyleProfile(
        drinks_per_week=profile.drinks_per_week,
        is_smoker=profile.is_smoker,
        is_pregnant_or_nursing=profile.is_pregnant_or_nursing,
        condition_codes=frozenset(condition.condition_code.value for condition in conditions),
        age=relativedelta(today, user.birth_date).years if user.birth_date else None,
    )


async def _lifestyle_drugs(prescription: ConfirmedPrescription) -> list[LifestyleDrug]:
    """확정 처방에서 공공데이터와 이어진 약만 LifestyleDrug로 바꿉니다. 이어지지 않은 약은 고를 주의사항이 없어 제외합니다."""
    drugs = []
    for drug in prescription["drugs"]:
        row = await Drug.get_or_none(id=drug["drug_id"]) if drug["drug_id"] else None
        if row is None:
            continue
        drugs.append(
            LifestyleDrug(
                prescription_item_id=drug["prescription_item_id"],
                drug_id=row.id,
                drug_name=drug["drug_name"],
                precautions=row.precautions,
                data_source=row.data_source,
                data_fetched_at=row.data_fetched_at,
            )
        )
    return drugs


async def _write_lifestyle(guide: Guide, writer: LifestyleWriter | None) -> WrittenGuide:
    """약 주의사항에서 건강 프로필에 맞는 줄을 골라 생활습관 가이드 본문을 생성합니다(명세 7-7 처리 순서 2~4).

    고른 줄이 없으면 LLM을 호출하지 않고 `items`가 빈 본문을 반환합니다(명세 7-1 비고).
    """
    from app.services.prescription_query import get_confirmed_prescription  # 순환 참조 방지 (_write_medication과 동일)

    user_id = guide.user_id  # type: ignore[attr-defined]
    prescription = await get_confirmed_prescription(guide.prescription_id)  # type: ignore[attr-defined]
    profile = await _lifestyle_profile(user_id)
    topics = topics_for(profile)
    cards = build_cards(await _lifestyle_drugs(prescription), topics)
    # 실제 읽은 프로필·실제로 부른 프롬프트 기준으로 저장 ([다시 시도] 포함, 7-1 used_default_profile, 7-7 비고)
    await Guide.filter(id=guide.id).update(
        used_default_profile=profile is None,
        prompt_version_id=await _prompt_version_id(LIFESTYLE_PROMPT) if cards else None,
    )
    if cards:
        llm_text = await (writer or _lifestyle_writer()).write(cards, topics, user_id=user_id)
        apply_llm_text(cards, llm_text)
    return WrittenGuide(
        content=build_lifestyle_content(cards, topics),
        prescription=prescription,
        replace=apply_lifestyle_fallbacks,
        user_conditions=sorted(profile.condition_codes) if profile else [],
    )


async def _verify_written(
    guide_id: int, kind: GuideType, written: WrittenGuide, drug_names: frozenset[str]
) -> tuple[GuideStatus, dict[str, Any] | None, dict[str, Any] | None, Exception | None]:
    """`verify_guide()` 검증 결과를 바탕으로 저장할 상태와 본문을 결정합니다(명세 7-7 처리 순서 5~6).

    - 검증 통과: `completed`
    - 일부 항목 불일치(`item_checks`): 명세 7-1 비고 표 기준으로 대체한 뒤 `completed_with_replacements`
    - 두 경우 모두 `written.mark()`를 씌웁니다. 복약은 원문과 유사도 0.75 이상인 문장에 `check: "verified"`(`check_evidence()`, 명세 6-6, VERI-003 3차).
      대조를 못 하면 표시 없이 저장하고 상태는 그대로입니다.
    - 약 단위 실패(`item_id` 누락) 또는 검증 함수 예외: 오류 기록 후 `failed` 처리(`content`는 `NULL`)

    반환: `(상태, 본문, 검증 결과, 예외)`. 검증 결과·예외는 `record_guide_attempt()`(명세 6-5)에 넘깁니다.
    """
    try:
        result = verify_guide(
            written.content,
            written.prescription,
            guide_id=guide_id,
            kind=kind.value,
            user_conditions=written.user_conditions,
            drug_names=drug_names,
        )
    except VerifyError as e:
        logger.error("verify_guide error: guide_id=%s error=%s", guide_id, e)
        return GuideStatus.FAILED, None, None, e
    # 약 단위 실패는 코드 틀 오류 (명세 7-7, 숫자 불일치·빠진 약)
    drug_level = sorted({r["type"] for r in result["fail_reasons"] if r["item_id"] is None})
    if drug_level:
        logger.error("guide drug-level check failed: guide_id=%s types=%s", guide_id, drug_level)
        return GuideStatus.FAILED, None, result, None
    if result["item_checks"]:
        replaced = written.replace(written.content, result["item_checks"])
        return GuideStatus.COMPLETED_WITH_REPLACEMENTS, await written.mark(replaced), result, None
    return GuideStatus.COMPLETED, await written.mark(written.content), result, None


async def run_guide_generation(
    guide_id: int,
    writer: MedicationWriter | LifestyleWriter | None = None,
    *,
    use_cache: bool = True,
    attempt_type: AttemptType = AttemptType.INITIAL,
) -> None:
    """가이드를 생성합니다. 백그라운드에서 실행되므로 요청(Request)의 DB 세션을 사용하지 않습니다.

    - 복약 가이드: 확정 처방 → LLM 설명 생성 → `build_content()` → `verifying` → `verify_guide()` 검증 →
    `completed` 또는 `completed_with_replacements` 순서로 처리합니다(명세 7-7 처리 순서 2~6).
    LLM 오류·응답 형식 오류·처방 미존재·5분 초과 시 `failed` 처리하며 `content`는 `NULL`로 저장합니다(`GUIDE-007`).
    - 생활습관 가이드: 확정 처방·건강 프로필 → 카드 선별 → LLM 설명 생성 후 같은 순서로 처리합니다. 고른 줄이 없으면 LLM 없이 `items: []`로 완성합니다.
    - `writer`: 테스트에서 가짜 작성기를 주입할 때만 사용하며, 미지정 시 유형별 작성기를 사용합니다.
    - `use_cache`: 같은 입력으로 다 만든 가이드를 다시 쓸지(NFR-013). '다시 만들기'(GUIDE-005)를 만들면 False로 부릅니다. 생활습관 가이드는 캐시를 쓰지 않습니다.
    - `attempt_type`: 이번 시도 종류(VERI-006). 첫 생성 `initial`, 7-2 [다시 시도] `user_retry`, 다시 만들기 `manual_regenerate`.
      상태를 마지막으로 바꾸기 직전에 `record_guide_attempt()`로 `guide_attempts`에 한 줄 남깁니다(명세 6-5, 두 가이드 모두).
    """
    guide = await Guide.get_or_none(id=guide_id)
    # '만드는 중'인 행만 진행 (이미 끝난 가이드를 늦게 실행된 작업이 덮어쓰지 않도록 조치)
    if guide is None or guide.status != GuideStatus.GENERATING:
        logger.warning("guide not generating, skipped: guide_id=%s", guide_id)
        return

    prompt = LIFESTYLE_PROMPT if guide.guide_type == GuideType.LIFESTYLE else MEDICATION_PROMPT
    prompt_version_id: int | None = None  # 시도 기록용 (가이드 행의 값은 _write_*가 저장, #264)
    try:
        async with asyncio.timeout(GUIDE_TIMEOUT.total_seconds()):
            prompt_version_id = await _prompt_version_id(prompt)
            drug_names = await load_drug_names()  # 상표명 사전 조회(VERI-004 ⓑ, #224 리뷰), DB 오류 시 failed 처리
            if guide.guide_type == GuideType.LIFESTYLE:
                written = await _write_lifestyle(guide, writer)  # type: ignore[arg-type]
            else:
                written = await _write_medication(guide, writer, use_cache=use_cache, drug_names=drug_names)  # type: ignore[arg-type]
    except Exception as e:  # 오류 종류와 상관없이 failed 처리 ('만드는 중'에 멈춤 방지)
        logger.warning("guide generation failed: guide_id=%s error=%s", guide_id, type(e).__name__)
        await save_job_error(
            job_name="generate_guide",
            target_id=guide_id,
            error_type=type(e).__name__,
            user_id=guide.user_id,  # type: ignore[attr-defined]
        )
        await record_guide_attempt(guide_id, attempt_type=attempt_type, prompt_version_id=prompt_version_id, error=e)
        await _change_status(guide_id, GuideStatus.GENERATING, GuideStatus.FAILED, content=None)
        return

    if not await _change_status(guide_id, GuideStatus.GENERATING, GuideStatus.VERIFYING):
        return
    result: dict[str, Any] | None = None
    error: Exception | None = None
    try:
        status, checked, result, error = await _verify_written(guide_id, guide.guide_type, written, drug_names)
    except Exception as e:  # 검증·문장 대체 중 예상 못 한 오류 발생 시 `failed` 처리 (`verifying` 상태에 머무름 방지)
        logger.error("guide verify step failed: guide_id=%s error=%s", guide_id, type(e).__name__)
        status, checked, error = GuideStatus.FAILED, None, e
    if status == GuideStatus.FAILED:  # 검증 오류·약 단위 실패는 예외 없이 failed로 돌아와서 여기서 함께 기록
        await save_job_error(
            job_name="generate_guide",
            target_id=guide_id,
            error_type=type(error).__name__ if error else "VerifyFailed",
            user_id=guide.user_id,  # type: ignore[attr-defined]
        )
    await record_guide_attempt(
        guide_id, attempt_type=attempt_type, prompt_version_id=prompt_version_id, result=result, error=error
    )
    await _change_status(guide_id, GuideStatus.VERIFYING, status, content=checked)
