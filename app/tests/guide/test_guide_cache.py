"""복약 가이드 캐시(app/services/guide_cache.py, REQ-NFR-013) 테스트. 해시·옮겨 쓰기는 DB 없이, 후보 찾기는 테스트 DB로."""

import copy
import re
from datetime import date, datetime, timedelta
from unittest.mock import patch

from tortoise.contrib.test import TestCase

from app.core import config
from app.core.llm.prompts import GUIDE_MEDICATION_V1, PromptRef
from app.models.enums import DrugDataSource, GuideStatus, GuideType, PrescriptionSource, PromptKind
from app.models.guides import Guide
from app.models.prescriptions import Prescription
from app.models.users import User
from app.services.guide_cache import find_cached_content, guide_input_hash, reuse_content
from app.services.medication_guide import MedicationDrug, MedicationWriter

MODEL = "claude-haiku-5-5"


def drug(item_id: int = 1, **kw) -> MedicationDrug:
    """공공데이터와 이어진 약 하나 (값은 테스트용)."""
    base = {
        "prescription_item_id": item_id,
        "drug_name": "아모잘탄정5/50밀리그램",
        "has_public_data": True,
        "drug_id": 10,
        "data_source": DrugDataSource.EASY_DRUG,
        "data_fetched_at": date(2026, 11, 20),
        "precautions": "어지러움이 나타날 수 있습니다.",
        "side_effects": None,
    }
    return MedicationDrug(**{**base, **kw})


def hash_of(drugs: list[MedicationDrug]) -> str:
    return guide_input_hash(drugs, prompt=GUIDE_MEDICATION_V1, model=MODEL)


def content_for(item_ids: list[int]) -> dict:
    """7-1 medication.content 모양. 항목마다 검증 결과(check)가 이미 들어 있는 완성 가이드."""
    checked = {"status": "verified"}
    drugs = []
    for no, item_id in enumerate(item_ids, start=1):
        drugs.append(
            {
                "prescription_item_id": item_id,
                "drug_name": f"약{no}",
                "has_public_data": True,
                "cautions": [{"item_id": f"d{no}-c1", "text": "어지러울 수 있어요.", "sources": [], "check": checked}],
                "side_effects": [
                    {
                        "item_id": f"d{no}-s1",
                        "symptom": "두통",
                        "what_to_do": "쉬어요.",
                        "sources": [],
                        "check": checked,
                    }
                ],
                "see_doctor_if": [{"item_id": f"d{no}-h1", "text": "숨이 차요.", "sources": [], "check": checked}],
            }
        )
    return {"drugs": drugs, "sources": []}


def all_checks(content: dict) -> list:
    return [
        item["check"]
        for d in content["drugs"]
        for key in ("cautions", "side_effects", "see_doctor_if")
        for item in d[key]
    ]


def test_hash_is_64_hex_and_stable():
    h = hash_of([drug()])
    assert re.fullmatch(r"[0-9a-f]{64}", h)
    assert h == hash_of([drug()])


def test_hash_ignores_prescription_item_id():
    assert hash_of([drug(1)]) == hash_of([drug(99)])


def test_hash_changes_with_public_data():
    assert hash_of([drug()]) != hash_of([drug(data_fetched_at=date(2026, 12, 1))])
    assert hash_of([drug()]) != hash_of([drug(precautions="다른 원문")])


def test_hash_changes_with_prompt_model_and_order():
    a, b = drug(1, drug_id=10), drug(2, drug_id=11, drug_name="리바로정 2mg")
    assert hash_of([a, b]) != hash_of([b, a])
    assert guide_input_hash([a], prompt=GUIDE_MEDICATION_V1, model="m1") != guide_input_hash(
        [a], prompt=GUIDE_MEDICATION_V1, model="m2"
    )
    v2 = PromptRef(PromptKind.GUIDE_MEDICATION, "v2")
    assert guide_input_hash([a], prompt=GUIDE_MEDICATION_V1, model="m1") != guide_input_hash([a], prompt=v2, model="m1")


def test_hash_changes_with_effort():
    # 같은 모델·프롬프트로 effort low일 때 만든 가이드를 다시 쓰지 않음
    before = hash_of([drug()])
    with patch("app.services.guide_cache.MEDICATION_EFFORT", "low"):
        assert hash_of([drug()]) != before


def test_reuse_content_remaps_item_ids():
    out = reuse_content(content_for([1, 2]), [drug(501), drug(502, drug_id=11)])
    assert [d["prescription_item_id"] for d in out["drugs"]] == [501, 502]


def test_reuse_content_clears_checks():
    out = reuse_content(content_for([1, 2]), [drug(501), drug(502, drug_id=11)])
    checks = all_checks(out)
    assert len(checks) == 6
    assert all(c is None for c in checks)


def test_reuse_content_does_not_touch_source():
    source = content_for([1])
    before = copy.deepcopy(source)
    reuse_content(source, [drug(501)])
    assert source == before


class FindCachedContentTest(TestCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.user = await User.create(kakao_id="kakao-cache", nickname="캐시테스터")
        self.other = await User.create(kakao_id="kakao-cache-2", nickname="다른회원")
        self.hash = "a" * 64

    async def make_guide(
        self,
        user=None,
        *,
        status=GuideStatus.COMPLETED,
        content=None,
        input_hash=None,
        guide_type=GuideType.MEDICATION,
        minutes_ago=0,
    ) -> Guide:
        rx = await Prescription.create(user=user or self.user, source=PrescriptionSource.MANUAL)
        guide = await Guide.create(
            user=user or self.user,
            prescription=rx,
            guide_type=guide_type,
            status=status,
            content=content,
            input_hash=input_hash or self.hash,
        )
        updated = datetime.now(config.TIMEZONE) - timedelta(minutes=minutes_ago)
        await Guide.filter(id=guide.id).update(updated_at=updated)
        return guide

    async def test_find_returns_latest_finished(self):
        await self.make_guide(content=content_for([1]), minutes_ago=10)
        newest = await self.make_guide(content=content_for([2]), minutes_ago=1)
        me = await self.make_guide(status=GuideStatus.GENERATING)

        found = await find_cached_content(self.hash, exclude_guide_id=me.id)

        assert found is not None
        assert found[0] == newest.id
        assert found[1]["drugs"][0]["prescription_item_id"] == 2

    async def test_find_skips_self_and_unfinished(self):
        me = await self.make_guide(content=content_for([1]))
        for status in (GuideStatus.GENERATING, GuideStatus.VERIFYING, GuideStatus.FAILED):
            await self.make_guide(status=status, content=content_for([3]))
        await self.make_guide(content=None)

        assert await find_cached_content(self.hash, exclude_guide_id=me.id) is None

    async def test_find_skips_replaced_guide(self):
        # 대체(completed_with_replacements)는 그 처방 검증 결과가 섞여 있어서 다시 쓰지 않음 (리뷰 2)
        await self.make_guide(status=GuideStatus.COMPLETED_WITH_REPLACEMENTS, content=content_for([1]))
        me = await self.make_guide(status=GuideStatus.GENERATING)

        assert await find_cached_content(self.hash, exclude_guide_id=me.id) is None

    async def test_find_ignores_other_hash_and_lifestyle(self):
        await self.make_guide(content=content_for([1]), input_hash="b" * 64)
        await self.make_guide(content=content_for([1]), guide_type=GuideType.LIFESTYLE)
        me = await self.make_guide(status=GuideStatus.GENERATING)

        assert await find_cached_content(self.hash, exclude_guide_id=me.id) is None

    async def test_find_reuses_other_users_guide(self):
        theirs = await self.make_guide(self.other, content=content_for([1]))
        me = await self.make_guide(status=GuideStatus.GENERATING)

        found = await find_cached_content(self.hash, exclude_guide_id=me.id)

        assert found is not None and found[0] == theirs.id


def test_hash_changes_with_content_rules_version():
    # 가이드 내용 규칙(항목 수·출처 이름 등)을 바꾸면 예전 가이드를 다시 쓰지 않도록 키가 바뀜 (리뷰 1)
    before = hash_of([drug()])
    with patch("app.services.guide_cache.MEDICATION_CONTENT_VERSION", "test-next"):
        assert hash_of([drug()]) != before


class _PromptClient:
    """작성기가 보낸 프롬프트만 기록하는 가짜 LLM 클라이언트."""

    def __init__(self):
        self.prompt = None

    async def complete(self, *, prompt, **kw):
        self.prompt = prompt
        return "{}"


async def test_writer_uses_shared_medication_prompt():
    # 캐시 키와 작성기가 같은 상수를 봐야 프롬프트를 올릴 때 한쪽만 바뀌지 않음 (#253 리뷰)
    v3 = PromptRef(PromptKind.GUIDE_MEDICATION, "v3")
    client = _PromptClient()
    with patch("app.services.medication_guide.MEDICATION_PROMPT", v3):
        await MedicationWriter(client).write([drug()], user_id=None)
    assert client.prompt == v3
