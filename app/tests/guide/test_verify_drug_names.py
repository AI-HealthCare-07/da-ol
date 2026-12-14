"""verify_rules_v4 (NFR-014 검증 성능): ⓑ 상표명 사전(drug_names)·ⓓ 한글 숫자 용량, load_drug_names() 캐시.

사전은 실제 drugs 대신 가상 제품명 목록으로 만듭니다. 상표명은 걸리는지 보려고 쓰는 것이고, 서비스 문장에는 쓰지 않아요.
"""

from datetime import date

import pytest
from tortoise.contrib.test import TestCase

from app.models.drugs import Drug
from app.models.enums import DrugDataSource
from app.services import drug_names as dn
from app.services.drug_names import build_drug_names, drug_name_stems, load_drug_names
from app.services.guide_verify import verify_guide
from app.services.text_rules import normalize_drug_name
from app.services.verify_rules import VERIFY_RULES_VERSION, allowed_drug_names, find_dose_numbers, find_unknown_drugs
from app.tests.guide.test_verify_guide_medication import AMLO, confirmed_drug, guide_drug, medication, prescription

PRODUCTS = [
    "타이레놀정500밀리그람",
    "판피린큐액",
    "판피린티정",
    "탁센연질캡슐",
    "탁센400이부프로펜연질캡슐",
    "펜잘500정",  # 2글자인데 같은 이름 제품이 하나뿐 → 넣지 않음
    "제일포도당주사액",
    "제일정",  # 2글자 + 제품 2개지만 보통 낱말 "제일"이라 verify_rules가 뺌
    "콜레스티라민산",
    "콜레스티폴정",
    "노바스크정5밀리그램",
    "그래서산20밀리그램",  # 제형 "산"을 뺀 줄기가 접속사 "그래서"와 같음 (#264 리뷰)
]
NAMES = build_drug_names(normalize_drug_name(p) for p in PRODUCTS)


# ── drug_names ──


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("타이레놀정500mg", {"타이레놀정", "타이레놀"}),
        ("판콜에이내복액", {"판콜에이내복액", "판콜에이"}),
        ("게보린소프트연질캡슐", {"게보린소프트연질캡슐", "게보린소프트"}),
        ("타이레놀콜드-에스정", {"타이레놀콜드-에스정", "타이레놀콜드-에스"}),
        ("탁센400이부프로펜연질캡슐", set()),  # 숫자 앞 "탁센"은 2글자라 줄기 아님(아래 build에서 따로)
        ("123정", set()),
    ],
)
def test_drug_name_stems(name, expected):
    assert drug_name_stems(name) == expected


def test_build_adds_family_prefix_and_short_brand():
    assert "판피린" in NAMES  # 판피린큐·판피린티가 같이 쓰는 앞부분
    assert "탁센" in NAMES  # 2글자, 같은 이름 제품 2개
    assert "펜잘" not in NAMES  # 2글자, 제품 1개
    assert "타이레놀" in NAMES and "타이레" not in NAMES  # 타이레놀 제품이 하나뿐이라 앞부분은 넣지 않음


# ── ⓑ 상표명 ──


@pytest.mark.parametrize(
    ("text", "found"),
    [
        ("타이레놀을 같이 드셔도 괜찮아요.", ["타이레놀"]),
        ("증상이 있으면 판피린을 드셔 보세요.", ["판피린"]),
        ("판피린큐와 함께 드시면 더 좋아요.", ["판피린큐"]),
        ("탁센을 같이 드셔도 돼요.", ["탁센"]),
        ("탁센", ["탁센"]),
    ],
)
def test_brand_names_are_found(text, found):
    assert find_unknown_drugs(text, [], NAMES) == found


@pytest.mark.parametrize(
    "text",
    [
        "콜레스테롤이 높은 음식은 줄여 주세요.",  # 줄기 "콜레스"와 겹치는 보통 낱말
        "제일 중요한 것은 정해진 시간에 드시는 거예요.",  # 2글자 보통 낱말
        "탁센트 같은 말은 2글자 상표+조사가 아니라 통과해요.",
        "12세 미만 어린이는 의사·약사와 상의해 주세요.",
        "어지러울 수 있어요. 그래서 운전할 때는 주의해 주세요.",  # 접속사 "그래서"
    ],
)
def test_common_words_are_not_brand_names(text):
    assert find_unknown_drugs(text, [], NAMES) == []


def test_prescribed_brand_is_allowed():
    allowed = allowed_drug_names([AMLO])  # 노바스크정5밀리그램
    assert find_unknown_drugs("노바스크를 드시는 동안 어지러울 수 있어요.", allowed, NAMES) == []


def test_without_drug_names_brand_is_not_checked():
    assert find_unknown_drugs("타이레놀을 같이 드셔도 괜찮아요.", []) == []


def test_vitamin_k_food_sentence_passes_with_dictionary():
    # drugs에 "비타민"으로 시작하는 제품이 2개 이상이면 줄기 "비타민"이 생겨요. 와파린 식단 카드의 "비타민 K"는 통과(#180)
    names = build_drug_names(["비타민씨정1000mg", "비타민이연질캡슐", "쿠마딘정2mg"])
    assert "비타민" in names
    coumadin = confirmed_drug(505, "쿠마딘정2밀리그램", drug_id=1401, ingredient="와파린나트륨")
    allowed = allowed_drug_names([coumadin])
    text = "비타민 K가 많은 시금치·브로콜리 같은 녹색 채소를 갑자기 많이 드시지 마세요."

    assert find_unknown_drugs(text, allowed) == []
    assert find_unknown_drugs(text, allowed, names) == []
    assert find_unknown_drugs("비타민C와 홍삼을 같이 드시지 마세요.", allowed, names) == ["비타민", "홍삼"]


def test_brand_before_disease_name_is_not_drug():
    names = build_drug_names(["아스피린정100mg"])
    assert find_unknown_drugs("아스피린 천식이 있었던 분은 알려 주세요.", [], names) == []


# ── ⓓ 한글 숫자 ──


@pytest.mark.parametrize(
    "text",
    [
        "이 약은 한 번에 두 알씩 드세요.",
        "하루 세 번 드세요.",
        "하루에 두 번 식후에 드세요.",
        "한 번에 세 캡슐씩 드세요.",
        "매일 한 번 드세요.",
        "두 정씩 드세요.",
        "일곱 알씩 드세요.",
        "한 번에 열 알을 드세요.",
        "여덟 캡슐씩 드세요.",
        "하루 아홉 번 드세요.",
        "이 약은 하루 세 번 식사 후 30분 뒤에 드세요.",
        "하루두번 드세요.",
        "한두 알씩 드세요.",
        "두세 알씩 드세요.",
        "하루 한두 번 드세요.",
    ],
)
def test_korean_dose_numbers_are_found(text):
    assert find_dose_numbers(text)


@pytest.mark.parametrize(
    "text",
    [
        "세포가 손상될 수 있어요.",
        "네 정도면 괜찮아요.",
        "한 번 더 확인해 주세요.",
        "두 알아 두시면 좋아요.",
        "하루 30분 걷기를 해 보세요.",
        "열이 나면 의사·약사에게 알려 주세요.",
        "열 정도 지나면 괜찮아져요.",
        "일곱 시에 드세요.",
        "열심히 걷는 것이 좋아요.",
        # 하루 횟수지만 약과 상관없는 일 (#224 리뷰)
        "하루 한 번 30분 정도 가볍게 걸어 보세요.",
        "하루 두 번 혈압을 재서 적어 두세요.",
        "하루 세 번 식사를 거르지 마세요.",
    ],
)
def test_non_dose_korean_numbers_pass(text):
    assert find_dose_numbers(text) == []


# ── verify_guide에 넘기기 ──


def test_verify_guide_uses_drug_names():
    guide = medication(guide_drug(1, AMLO, cautions=["타이레놀을 같이 드셔도 괜찮아요."]))
    rx = prescription(AMLO)

    with_names = verify_guide(guide, rx, guide_id=1, drug_names=NAMES)
    without = verify_guide(guide, rx, guide_id=1)

    assert with_names["rules_version"] == VERIFY_RULES_VERSION == "verify_rules_v4"
    assert [(r["type"], r["item_id"], r["detail"]) for r in with_names["fail_reasons"]] == [
        ("unknown_drug", "d1-c1", "타이레놀")
    ]
    assert without["passed"] is True


def test_verify_guide_flags_korean_dose():
    guide = medication(guide_drug(1, AMLO, cautions=["이 약은 하루 두 번 드세요."]))
    result = verify_guide(guide, prescription(AMLO), guide_id=1)
    assert [(r["type"], r["detail"]) for r in result["fail_reasons"]] == [("forbidden", "약 용량·횟수 숫자")]


# ── load_drug_names (DB) ──


class LoadDrugNamesTest(TestCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        dn.clear_drug_names_cache()
        for i, name in enumerate(["판피린큐액", "판피린티정"], start=1):
            await Drug.create(
                item_seq=f"nfr014-{i}",
                item_name=name,
                item_name_norm=normalize_drug_name(name),
                data_fetched_at=date(2026, 12, 10),
                data_source=DrugDataSource.PERMIT,
            )

    async def asyncTearDown(self):
        dn.clear_drug_names_cache()
        await super().asyncTearDown()

    async def test_reads_drugs_once_and_caches(self):
        names = await load_drug_names()
        assert "판피린" in names

        await Drug.filter(item_seq__startswith="nfr014-").delete()
        assert await load_drug_names() is names  # 두 번째는 DB를 읽지 않음


class LoadDrugNamesEmptyTest(TestCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        dn.clear_drug_names_cache()

    async def asyncTearDown(self):
        dn.clear_drug_names_cache()
        await super().asyncTearDown()

    async def test_empty_dictionary_is_not_cached(self):
        # 새 DB에서 drugs 적재 전에 서버가 먼저 떠도, 적재 뒤에는 상표명 검사가 켜져야 해요 (#224 리뷰)
        assert "타이레놀" not in await load_drug_names()

        await Drug.create(
            item_seq="nfr014-empty",
            item_name="타이레놀정500밀리그람",
            item_name_norm=normalize_drug_name("타이레놀정500밀리그람"),
            data_fetched_at=date(2026, 12, 10),
            data_source=DrugDataSource.PERMIT,
        )
        assert "타이레놀" in await load_drug_names()
