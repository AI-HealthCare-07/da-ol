"""가이드 조회·재시도·다시 만들기(API 명세서 7-1 ~ 7-3, GUIDE-001·004·005·006·007). 담당: AI B 유정 (다시 만들기 채민)

- `get_prescription_guides()`: 7-1 처방 1건의 복약·생활습관 가이드를 조회합니다. 생성 중이면 현재 상태만 반환합니다.
- `retry_guides()`: 7-2 실패한 가이드를 생성 중 상태로 되돌리고 생성 작업을 재등록합니다.
- `regenerate_guides()`: 7-2-1 다 만든 가이드를 캐시 없이 새로 만듭니다(GUIDE-005 2차, 하루 3회).
- `list_guides()`: 7-3 내 가이드 목록을 조회합니다. 상태는 복약 가이드 기준입니다.
"""

from datetime import date, datetime
from typing import Any

from fastapi import BackgroundTasks
from tortoise.exceptions import IntegrityError
from tortoise.transactions import in_transaction

from app.core import config
from app.core.queue import enqueue_guide
from app.dtos.prescription import ConfirmedDrug
from app.dtos.users import kst_today
from app.models.enums import AttemptType, GuideStatus, GuideType
from app.models.guides import Guide
from app.models.prescriptions import Prescription, PrescriptionItem
from app.models.users import HealthProfile
from app.services.guide_rules import IN_PROGRESS_STATUSES, is_guide_timed_out
from app.services.guide_service import change_guide_status
from app.services.guide_text import build_easy_text
from app.services.prescription_query import (
    PrescriptionNotFoundError,
    display_drug_name,
    get_confirmed_prescription,
    shown_guide_status,
)

# 면책 문구 (GUIDE-006, 명세 7-1 예시)
DISCLAIMER = "본 안내는 참고용이며, 의사·약사의 진료와 복약지도를 대체하지 않습니다."
FINISHED_STATUSES = (GuideStatus.COMPLETED, GuideStatus.COMPLETED_WITH_REPLACEMENTS)
GUIDE_TYPES = (GuideType.MEDICATION, GuideType.LIFESTYLE)
REGEN_LIMIT = 3  # 처방 하나에 하루 '다시 만들기' 횟수 (GUIDE-005)


class GuideNotFailedError(Exception):
    """다시 시도할 가이드가 없음(이미 완성됐거나 만드는 중). API는 GUIDE_NOT_FAILED(409)."""


class GuideNotCompletedError(Exception):
    """다시 만들 수 없음: 복약 가이드가 다 만든 상태가 아님. API는 GUIDE_NOT_COMPLETED(409)."""


class GuideRegenLimitError(Exception):
    """오늘 '다시 만들기' 3회를 다 씀. API는 RATE_LIMITED(429)."""


def regen_left(guide: Guide, today: date) -> int:
    """오늘(KST) 남은 '다시 만들기' 횟수. `regen_date`가 오늘이 아니면 REGEN_LIMIT입니다(7-1·7-2-1)."""
    if guide.regen_date != today:
        return REGEN_LIMIT
    return max(REGEN_LIMIT - guide.regen_count, 0)


async def _check_owner(prescription_id: int, user_id: int) -> None:
    """처방이 없거나 다른 회원의 처방이면 PrescriptionNotFoundError (API는 404)."""
    prescription = await Prescription.get_or_none(id=prescription_id)
    if prescription is None or prescription.user_id != user_id:  # type: ignore[attr-defined]
        raise PrescriptionNotFoundError(prescription_id)


async def _load_guides(prescription_id: int) -> dict[GuideType, Guide]:
    """처방별 가이드 행을 유형별로 조회합니다. 5분을 초과해 멈춘 생성 중 행은 즉시 `failed`로 갱신합니다(7-1 비고 ②)."""
    guides: dict[GuideType, Guide] = {}
    for guide in await Guide.filter(prescription_id=prescription_id):
        if is_guide_timed_out(guide.status, guide.updated_at):
            if await change_guide_status(guide.id, guide.status, GuideStatus.FAILED, content=None):
                guide.status = GuideStatus.FAILED
                guide.content = None
            else:  # 늦게 끝난 생성 결과 유지(`failed` 덮어쓰기 방지)
                guide = await Guide.get(id=guide.id)
        guides[guide.guide_type] = guide
    return guides


def _how_to_take(drug: ConfirmedDrug) -> dict[str, Any]:
    """7-1 `how_to_take` 조회 시점의 확정 처방 값으로 채웁니다(복용 조건 변경 시 가이드와 처방 불일치 방지)."""
    return {
        "dose_per_time": drug["dose_per_time"],
        "times_per_day": drug["times_per_day"],
        "total_days": drug["total_days"],
        "as_needed": drug["is_as_needed"],  # 화면의 필요시 약 구분용 (12/09 회의 안건 5)
        # 필요시 약과 needs_check 회차는 시각이 없어 제외 (7-1 비고)
        "dose_times": [dose["dose_time"] for dose in drug["doses"] if dose["dose_time"]],
        # 오늘 일과에서 먹지 않는 끼니의 회차(meal_skipped). 화면의 약사·의사 확인 안내용 (7-1 비고, #334 리뷰)
        "skipped_meals": [dose["meal"] for dose in drug["doses"] if dose["reason"] == "meal_skipped"],
        # 위 두 칸에 없는 회차의 번호(meal_unknown·timing_unknown). 시각이 빠진 회차의 안내 누락 방지 (7-1 비고, #359 리뷰)
        "unconfirmed_dose_nos": [
            dose["dose_no"] for dose in drug["doses"] if not dose["dose_time"] and dose["reason"] != "meal_skipped"
        ],
        "easy_text": build_easy_text(drug),
    }


async def _medication_content(guide: Guide) -> dict[str, Any]:
    """저장된 복약 가이드 내용에 약물별 `how_to_take`를 반영합니다. LLM을 재호출하지 않습니다(GUIDE-004)."""
    prescription = await get_confirmed_prescription(guide.prescription_id)  # type: ignore[attr-defined]
    confirmed = {drug["prescription_item_id"]: drug for drug in prescription["drugs"]}
    content = guide.content
    for entry in content["drugs"]:
        drug = confirmed.get(entry["prescription_item_id"])
        entry["how_to_take"] = _how_to_take(drug) if drug else None
    return content


async def _fallback_drugs(prescription_id: int) -> list[dict[str, Any]]:
    """실패 화면용 약물 기본 정보(7-1 실패 응답). 공공데이터에 정보가 없는 약물은 명칭만 포함됩니다."""
    items = await PrescriptionItem.filter(prescription_id=prescription_id).order_by("id").prefetch_related("drug")
    return [
        {
            "prescription_item_id": item.id,
            "drug_name": display_drug_name(item),
            "efficacy": item.drug.efficacy if item.drug else None,
            "usage_text": item.drug.usage_text if item.drug else None,
            "precautions": item.drug.precautions if item.drug else None,
            "data_fetched_at": item.drug.data_fetched_at if item.drug else None,
        }
        for item in items
    ]


async def _guide_body(guide: Guide | None, guide_type: GuideType, prescription_id: int) -> dict[str, Any]:
    """7-1 처방 1건의 복약·생활습관 가이드를 조회합니다. 처방이 없거나 다른 회원의 처방이면 PrescriptionNotFoundError를 발생시킵니다."""
    if guide is None or guide.status == GuideStatus.FAILED:
        body: dict[str, Any] = {"guide_id": guide.id if guide else None, "status": GuideStatus.FAILED.value}
        if guide_type == GuideType.MEDICATION:
            body["fallback"] = {"drugs": await _fallback_drugs(prescription_id)}
        return body

    body = {"guide_id": guide.id, "status": guide.status.value}
    if guide.status in FINISHED_STATUSES:
        body["created_at"] = guide.created_at.astimezone(config.TIMEZONE)
        if guide_type == GuideType.MEDICATION:
            body["regen_left"] = regen_left(guide, kst_today())
        body["content"] = await _medication_content(guide) if guide_type == GuideType.MEDICATION else guide.content
    return body


async def get_prescription_guides(prescription_id: int, *, user_id: int) -> dict[str, Any]:
    """7-1 처방 1건의 복약·생활습관 가이드를 조회합니다. 처방이 없거나 다른 회원의 처방이면 PrescriptionNotFoundError를 발생시킵니다."""
    await _check_owner(prescription_id, user_id)
    guides = await _load_guides(prescription_id)
    medication = guides.get(GuideType.MEDICATION)
    lifestyle = guides.get(GuideType.LIFESTYLE)
    # 생성 중·실패 응답에도 동일한 키를 포함 (프론트 응답 타입 단일화, 7-1 비고)
    return {
        "prescription_id": prescription_id,
        "is_outdated": medication.is_outdated if medication else None,
        # 건강 프로필을 쓰는 생활습관 가이드 기준 (복약 가이드는 프로필을 읽지 않음)
        "used_default_profile": lifestyle.used_default_profile if lifestyle else None,
        "disclaimer": DISCLAIMER,
        "medication": await _guide_body(medication, GuideType.MEDICATION, prescription_id),
        "lifestyle": await _guide_body(lifestyle, GuideType.LIFESTYLE, prescription_id),
    }


async def retry_guides(prescription_id: int, *, user_id: int, background_tasks: BackgroundTasks) -> dict[str, Any]:
    """7-2 실패한 가이드만 재생성합니다. 재생성할 가이드가 없으면 GuideNotFailedError를 발생시킵니다.

    상태를 generating으로 변경할 때 updated_at도 현재 시각으로 갱신되어 5분을 새로 계산합니다(change_guide_status).
    가이드 행이 없으면 새로 생성합니다. 생성 작업은 응답을 반환한 뒤 시작됩니다(7-7).
    """
    await _check_owner(prescription_id, user_id)
    guides = await _load_guides(prescription_id)
    body: dict[str, Any] = {"prescription_id": prescription_id}
    retried = False
    for guide_type in GUIDE_TYPES:
        guide = guides.get(guide_type)
        if guide is None:
            try:
                guide = await Guide.create(user_id=user_id, prescription_id=prescription_id, guide_type=guide_type)
            except IntegrityError:  # 동시 요청이 선행 생성 후 해당 요청이 생성한 작업 등록
                guide = await Guide.get(prescription_id=prescription_id, guide_type=guide_type)
                body[guide_type.value] = {"guide_id": guide.id, "status": guide.status.value}
                continue
        elif not await change_guide_status(guide.id, GuideStatus.FAILED, GuideStatus.GENERATING, content=None):
            # 실패 상태가 아닌 가이드는 유지 (이미 완료되었거나 생성 중)
            body[guide_type.value] = {"guide_id": guide.id, "status": guide.status.value}
            continue
        background_tasks.add_task(enqueue_guide, guide.id, attempt_type=AttemptType.USER_RETRY)  # VERI-006 시도 종류
        body[guide_type.value] = {"guide_id": guide.id, "status": GuideStatus.GENERATING.value}
        retried = True
    if not retried:
        raise GuideNotFailedError
    return body


async def regenerate_guides(prescription_id: int, *, user_id: int, background_tasks: BackgroundTasks) -> dict[str, Any]:
    """7-2-1 다 만든 가이드를 캐시 없이 새로 만듭니다(GUIDE-005). 이전 내용은 지웁니다.

    - 횟수는 복약 행의 `regen_date`·`regen_count`에만 셉니다(하루 3회, KST). 실패해도 돌려주지 않습니다.
    - 복약 행을 잠그고 상태 확인·횟수·`generating` 변경을 한 트랜잭션에서 해, 동시에 눌러도 한 번만 셉니다.
    - 생활습관은 만드는 중만 아니면 함께 다시 만들고, 행이 없으면 새로 만듭니다.
    """
    await _check_owner(prescription_id, user_id)
    await _load_guides(prescription_id)  # 5분 넘게 멈춘 생성 중 행을 먼저 failed로 (7-1과 같음)
    today = kst_today()
    now = datetime.now(config.TIMEZONE)
    # 지금 건강 프로필 기준으로 다시 만듦 → 7-1 배너(used_default_profile)도 같이 바뀜 (#275 리뷰)
    used_default = not await HealthProfile.exists(user_id=user_id)
    restart = {
        "status": GuideStatus.GENERATING,
        "content": None,
        "updated_at": now,
        "used_default_profile": used_default,
    }
    async with in_transaction() as conn:
        medication = (
            await Guide.filter(prescription_id=prescription_id, guide_type=GuideType.MEDICATION)
            .select_for_update()
            .using_db(conn)
            .first()
        )
        if medication is None or medication.status not in FINISHED_STATUSES:
            raise GuideNotCompletedError
        if regen_left(medication, today) == 0:
            raise GuideRegenLimitError
        count = medication.regen_count + 1 if medication.regen_date == today else 1
        await Guide.filter(id=medication.id).using_db(conn).update(regen_date=today, regen_count=count, **restart)
        restarted = [medication.id]

        lifestyle = (
            await Guide.filter(prescription_id=prescription_id, guide_type=GuideType.LIFESTYLE)
            .select_for_update()
            .using_db(conn)
            .first()
        )
        if lifestyle is None:
            lifestyle = await Guide.create(
                user_id=user_id,
                prescription_id=prescription_id,
                guide_type=GuideType.LIFESTYLE,
                used_default_profile=used_default,
                using_db=conn,
            )
            restarted.append(lifestyle.id)
        elif lifestyle.status not in IN_PROGRESS_STATUSES:
            await Guide.filter(id=lifestyle.id).using_db(conn).update(**restart)
            restarted.append(lifestyle.id)
    for guide_id in restarted:  # 커밋 뒤 등록, 캐시를 거치지 않음(NFR-013)
        background_tasks.add_task(
            enqueue_guide, guide_id, use_cache=False, attempt_type=AttemptType.MANUAL_REGENERATE
        )  # VERI-006 시도 종류
    lifestyle_status = GuideStatus.GENERATING if lifestyle.id in restarted else lifestyle.status
    return {
        "prescription_id": prescription_id,
        "medication": {"guide_id": medication.id, "status": GuideStatus.GENERATING.value},
        "lifestyle": {"guide_id": lifestyle.id, "status": lifestyle_status.value},
    }


async def list_guides(user_id: int, *, page: int = 1, size: int = 20) -> dict[str, Any]:
    """7-3 내 가이드 목록. 정렬은 내 약 목록(5장)과 같이 처방일(없으면 등록일) 최근 순입니다."""
    guides = await Guide.filter(user_id=user_id, guide_type=GuideType.MEDICATION).prefetch_related(
        "prescription__items"
    )
    # 같은 날이면 나중에 등록한 처방 우선 (등록 시각까지 같으면 id 기준)
    guides.sort(
        key=lambda g: (
            g.prescription.prescribed_date or g.prescription.created_at.astimezone(config.TIMEZONE).date(),
            g.prescription.created_at,
            g.prescription.id,
        ),
        reverse=True,
    )
    start = (page - 1) * size
    items = [
        {
            "prescription_id": guide.prescription.id,
            "hospital_name": guide.prescription.hospital_name,
            "prescribed_date": guide.prescription.prescribed_date,
            "drug_count": len(guide.prescription.items),
            "status": shown_guide_status(guide.status, guide.updated_at),
            "is_outdated": guide.is_outdated,
            "created_at": guide.created_at.astimezone(config.TIMEZONE),
        }
        for guide in guides[start : start + size]
    ]
    return {"items": items, "page": page, "size": size, "total": len(guides)}
