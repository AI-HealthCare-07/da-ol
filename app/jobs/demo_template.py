"""데모 원본 회원 만들기 (REQ-USER-014, 명세 4장 `POST /auth/demo`, ARCHITECTURE D12). 담당: 설아

`POST /auth/demo`는 이 원본 회원의 처방·시간표·가이드를 복사해 방문자마다 데모 회원을 만듭니다.
배포 때 한 번 실행합니다. 이미 있으면 아무것도 바꾸지 않고 끝납니다.

- 처방은 공용 테스트 처방(`docs/test-prescriptions/README.md`) 중 Case 07(만성질환 4종)과
  Case 05(식전·취침 전)입니다. 두 병원 처방이 한 약통에 모이는 모습을 보여 줍니다.
  Case 05의 모사프리드정 5mg는 같은 성분·용량의 원조약 가스모틴정 5mg로 넣습니다(복제약은 제조사 이름으로만 등록돼 정확 일치가 없음).
- 약은 실제 공공데이터(`drugs`, `SEED_` 제외)에서 이름으로 찾습니다. 하나라도 없으면 아무것도 만들지 않고 멈춥니다
  (AGENTS.md 7장: 약 정보는 `drugs`에서만).
- 가이드는 `create_prescription()`이 실제 파이프라인(큐 → 워커 → LLM → 검증)으로 만듭니다.

- 실행하면 가이드 4개가 다 만들어질 때까지 기다립니다(최대 3분). 하나라도 실패하면 실패로 끝납니다.
  `POST /auth/demo`는 원본 가이드가 다 만든 상태일 때만 복사하기 때문입니다.
- `--reset`: 원본 회원 한 명만 지우고(처방·기록·가이드는 CASCADE) 다시 만듭니다. 프롬프트가 바뀌었거나 가이드가
  실패했을 때 씁니다. 다른 회원·`drugs`·이미 만든 데모 회원(복사본)은 그대로입니다.

실행: `uv run python -m app.jobs.demo_template` (다시 만들기: `--reset`)
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import time
from collections.abc import Awaitable, Callable
from datetime import date, datetime
from typing import Any

from fastapi import BackgroundTasks
from tortoise import Tortoise
from tortoise.transactions import in_transaction

from app.core import config
from app.core.db.databases import TORTOISE_ORM
from app.core.llm.prompts import PromptNotRegistered, get_prompt_version_id
from app.models.drugs import Drug
from app.models.enums import ConsentType, GuideStatus, SignupType
from app.models.guides import Guide
from app.models.users import HealthProfile, User, UserConsent
from app.services.demo_service import DEMO_HEALTH_PROFILE, DEMO_PROFILE, DEMO_TEMPLATE_KAKAO_ID
from app.services.guide_service import is_guide_timed_out
from app.services.lifestyle_guide import LIFESTYLE_PROMPT
from app.services.medication_guide import MEDICATION_PROMPT
from app.services.prescription_service import create_prescription
from app.services.text_rules import normalize_drug_name

logger = logging.getLogger(__name__)

DEMO_TEMPLATE_NICKNAME = "데모원본"
WAIT_TIMEOUT_SECONDS = 600  # 가이드 하나 5분 제한(7-1). 큐에서 5분 가까이 기다렸다가 다시 세도 넉넉하게
WAIT_INTERVAL_SECONDS = 2
DONE_STATUSES = (GuideStatus.COMPLETED, GuideStatus.COMPLETED_WITH_REPLACEMENTS)  # 7-2-1 '다 만든 상태'와 같음
RESET_HINT = "`uv run python -m app.jobs.demo_template --reset`으로 다시 만들어 주세요"
PROMPT_HINT = "가이드 프롬프트를 먼저 등록해 주세요: `uv run python scripts/llm/register_prompts.py`"
WORKER_HINT = (
    "worker·redis가 켜져 있는지(`docker compose ps worker redis`, 로그는 `docker compose logs --tail 40 worker`) 보고"
)

# (끼니, 복용 조건, 분). 공용 테스트 처방 README의 정답값과 같습니다.
_Dose = tuple[str | None, str, int | None]


def _drug(name: str, times_per_day: int, total_days: int, doses: list[_Dose]) -> dict[str, Any]:
    return {"name": name, "times_per_day": times_per_day, "total_days": total_days, "doses": doses}


DEMO_TEMPLATE_PRESCRIPTIONS: list[dict[str, Any]] = [
    {  # Case 07 만성질환 다제약물(4종)
        "hospital_name": "화원대학내과",
        "drugs": [
            _drug("노바스크정 5mg", 1, 30, [("breakfast", "after_meal", 30)]),
            _drug("다이아벡스정 500mg", 2, 30, [("breakfast", "after_meal", 0), ("dinner", "after_meal", 0)]),
            _drug("크레스토정 10mg", 1, 30, [("dinner", "after_meal", 30)]),
            _drug("아스피린프로텍트정 100mg", 1, 30, [("breakfast", "after_meal", 30)]),
        ],
    },
    {  # Case 05 식전·취침 전 복용 조건
        "hospital_name": "구지속편한내과",
        "drugs": [
            _drug("란스톤엘에프디티정 30mg", 1, 14, [("breakfast", "before_meal", 30)]),
            _drug(
                "가스모틴정 5mg",  # Case 05의 모사프리드정 5mg와 같은 성분·용량. 모사프리드 복제약은 공공데이터에 제조사 이름으로만 있어 정확 일치가 없음
                3,
                14,
                [("breakfast", "before_meal", 30), ("lunch", "before_meal", 30), ("dinner", "before_meal", 30)],
            ),
            _drug("하루날디정 0.2mg", 1, 14, [(None, "bedtime", None)]),
        ],
    },
]


class DemoTemplateError(Exception):
    """원본 회원을 만들 수 없음(공공데이터에 없는 약 등)."""


async def _find_drug(name: str) -> Drug | None:
    return await Drug.filter(item_name_norm=normalize_drug_name(name)).exclude(item_seq__startswith="SEED_").first()


def _prescription_body(prescription: dict[str, Any], drug_ids: dict[str, int], start: date) -> dict[str, Any]:
    drugs = []
    for drug in prescription["drugs"]:
        doses = [
            {"dose_no": no, "meal": meal, "timing": timing, "offset_min": offset}
            for no, (meal, timing, offset) in enumerate(drug["doses"], start=1)
        ]
        drugs.append(
            {
                "drug_id": drug_ids[drug["name"]],
                "drug_name": drug["name"],
                "dose_per_time": {"text": "1정", "min": 1, "max": 1, "unit": "정", "parsed": True},
                "times_per_day": drug["times_per_day"],
                "total_days": drug["total_days"],
                "dosage": {
                    "parsed_by": "user",
                    "as_needed": False,
                    "doses": doses,
                    "cycle": {"type": "daily", "start_date": start.isoformat()},
                },
            }
        )
    return {"hospital_name": prescription["hospital_name"], "prescribed_date": start.isoformat(), "drugs": drugs}


async def create_demo_template(
    *, background_tasks: BackgroundTasks, now: datetime | None = None, reset: bool = False
) -> User | None:
    """원본 회원을 만들고 돌려줍니다. 이미 있으면 `None`(reset이면 지우고 다시 만듦).

    가이드 생성 작업은 `background_tasks`에 등록됩니다.
    """
    if not reset and await User.exists(kakao_id=DEMO_TEMPLATE_KAKAO_ID):
        return None

    # 지우거나 만들기 전에 준비가 됐는지 먼저 봅니다. 그래야 --reset이 실패해도 기존 원본 회원이 남습니다.
    await _check_guide_prompts()
    names = [drug["name"] for prescription in DEMO_TEMPLATE_PRESCRIPTIONS for drug in prescription["drugs"]]
    found = {name: await _find_drug(name) for name in names}
    missing = [name for name, drug in found.items() if drug is None]
    if missing:
        raise DemoTemplateError(f"공공데이터(drugs)에서 찾지 못한 약: {', '.join(missing)}")
    drug_ids = {name: drug.id for name, drug in found.items() if drug is not None}

    now_kst = (now or datetime.now(tz=config.TIMEZONE)).astimezone(config.TIMEZONE)
    async with in_transaction() as conn:
        if reset:  # 같은 트랜잭션에서 지워서, 만들다 실패하면 기존 원본 회원이 그대로 남음
            await User.filter(kakao_id=DEMO_TEMPLATE_KAKAO_ID).using_db(conn).delete()
        user = await User.create(
            kakao_id=DEMO_TEMPLATE_KAKAO_ID,
            nickname=DEMO_TEMPLATE_NICKNAME,
            is_profile_completed=True,
            signup_type=SignupType.DEMO,
            using_db=conn,
            **DEMO_PROFILE,
        )
        for consent_type in (ConsentType.TERMS, ConsentType.PRIVACY, ConsentType.SENSITIVE_HEALTH):
            await UserConsent.create(user=user, consent_type=consent_type, agreed=True, using_db=conn)
        await HealthProfile.create(user=user, using_db=conn, **DEMO_HEALTH_PROFILE)
        for prescription in DEMO_TEMPLATE_PRESCRIPTIONS:
            await create_prescription(
                conn,
                user.id,
                _prescription_body(prescription, drug_ids, now_kst.date()),
                source="manual",
                background_tasks=background_tasks,
                now=now_kst,
            )
    return user


async def _check_guide_prompts() -> None:
    """가이드가 지금 쓰는 프롬프트 버전이 DB에 있는지 봅니다. 없으면 워커가 LLM을 부르지 않고 바로 실패합니다."""
    for prompt in (MEDICATION_PROMPT, LIFESTYLE_PROMPT):
        try:
            await get_prompt_version_id(prompt)
        except PromptNotRegistered:
            raise DemoTemplateError(f"가이드 프롬프트 {prompt.name}가 등록되지 않았어요. {PROMPT_HINT}") from None


async def wait_for_template_guides(
    user_id: int,
    *,
    timeout: float = WAIT_TIMEOUT_SECONDS,
    interval: float = WAIT_INTERVAL_SECONDS,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    monotonic: Callable[[], float] = time.monotonic,
) -> None:
    """원본 회원의 가이드가 모두 다 만든 상태가 될 때까지 기다립니다. 실패하거나 시간이 넘으면 `DemoTemplateError`."""
    deadline = monotonic() + timeout
    while True:
        guides = await Guide.filter(user_id=user_id).values_list("status", "updated_at")
        statuses = [status for status, _ in guides]
        if any(status == GuideStatus.FAILED for status in statuses):
            raise DemoTemplateError(f"원본 회원 가이드 만들기에 실패했어요. 워커 로그를 보고 {RESET_HINT}")
        # 워커가 5분 안에 끝내지 못한 가이드(화면에서는 실패로 보임, 7-1). 워커가 꺼져 있으면 5분 뒤 여기서 멈춥니다
        if any(is_guide_timed_out(status, updated_at) for status, updated_at in guides):
            raise DemoTemplateError(f"워커가 5분 안에 가이드를 만들지 못했어요. {WORKER_HINT} {RESET_HINT}")
        if statuses and all(status in DONE_STATUSES for status in statuses):
            return
        if monotonic() >= deadline:
            raise DemoTemplateError(
                f"{int(timeout)}초 안에 원본 회원 가이드가 다 만들어지지 않았어요. 워커를 확인하고 {RESET_HINT}"
            )
        await sleep(interval)


async def main(*, reset: bool = False) -> None:
    await Tortoise.init(config=TORTOISE_ORM)
    try:
        background_tasks = BackgroundTasks()
        user = await create_demo_template(background_tasks=background_tasks, reset=reset)
        if user is None:
            existing = await User.get(kakao_id=DEMO_TEMPLATE_KAKAO_ID)
            logger.info("demo template already exists: user_id=%d", existing.id)
            await wait_for_template_guides(existing.id)
            return
        await background_tasks()  # 커밋 뒤에 가이드 생성 작업을 큐에 넣음(7-7)
        logger.info("demo template created, waiting for guides: user_id=%d", user.id)
        await wait_for_template_guides(user.id)
        logger.info("demo template ready: user_id=%d", user.id)
    finally:
        await Tortoise.close_connections()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="데모 원본 회원 만들기 (REQ-USER-014)")
    parser.add_argument("--reset", action="store_true", help="원본 회원 한 명만 지우고 다시 만듦")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    asyncio.run(main(reset=parser.parse_args().reset))
