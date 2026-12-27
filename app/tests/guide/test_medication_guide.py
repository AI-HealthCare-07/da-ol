"""복약 가이드 만들기 (app/services/medication_guide.py). DB·LLM 없이 가상 주의사항과 가짜 응답으로 확인합니다."""

import asyncio
import json
from datetime import date

import pytest

from app.core.llm.client import LlmCallFailed
from app.models.enums import DrugDataSource
from app.services import medication_guide
from app.services.medication_guide import (
    DrugSources,
    MedicationDrug,
    MedicationFormatError,
    MedicationWriter,
    apply_fallbacks,
    build_content,
    build_drug_sources,
    build_user_content,
    has_llm_target,
    split_for_calls,
    split_side_effects,
)

# 허가정보 형식을 흉내 낸 가상 주의사항 (실제 약 아님)
PERMIT_TEXT = """1. 경고
1) 이 약 복용 중 어지러움이 나타날 수 있다.
2. 다음 환자에는 투여하지 말 것.
1) 중증의 간장애 환자
3. 이상반응
1) 소화기계: 구역, 속쓰림
2) 드물게 발진이 나타날 수 있으며 이 경우 투여를 중지할 것.
4. 과량투여시의 처치
1) 과량 복용 시 대증요법을 실시한다.
5. 저장상의 주의사항
1) 습기를 피해 보관할 것.
"""


def drug(no, *, public=True, source=DrugDataSource.PERMIT, precautions=PERMIT_TEXT, side_effects=None):
    if not public:
        return MedicationDrug(prescription_item_id=500 + no, drug_name=f"처방전약{no}", has_public_data=False)
    return MedicationDrug(
        prescription_item_id=500 + no,
        drug_name=f"가상정{no}",
        has_public_data=True,
        drug_id=1200 + no,
        data_source=source,
        data_fetched_at=date(2026, 11, 24),
        precautions=precautions,
        side_effects=side_effects,
    )


def test_permit_sources_split_side_effects_and_skip_sections():
    sources = build_drug_sources(drug(1))
    caution, side = sources.caution, sources.side_effect
    assert "어지러움" in caution and "간장애" in caution
    assert "속쓰림" in side and "발진" in side
    assert "속쓰림" not in caution  # 이상반응 문단은 부작용으로만 분류
    assert "과량" not in caution and "습기" not in caution  # 과량투여·보관 문단 제외


def test_permit_sources_exact_output():
    # 문단 분류를 _permit_sections()로 옮긴 뒤에도 build_drug_sources() 결과가 같은지 고정 (#237 리뷰)
    assert build_drug_sources(drug(1)) == DrugSources(
        "1. 경고\n1) 이 약 복용 중 어지러움이 나타날 수 있다.\n2. 다음 환자에는 투여하지 말 것.\n1) 중증의 간장애 환자",
        "3. 이상반응\n1) 소화기계: 구역, 속쓰림\n2) 드물게 발진이 나타날 수 있으며 이 경우 투여를 중지할 것.",
        "2) 드물게 발진이 나타날 수 있으며 이 경우 투여를 중지할 것.",
    )


def test_easy_drug_sources_used_as_is():
    d = drug(
        1,
        source=DrugDataSource.EASY_DRUG,
        precautions="임부는 상의하십시오.",
        side_effects="발진이 나타나면 상의하십시오.",
    )
    assert build_drug_sources(d) == DrugSources("임부는 상의하십시오.", "발진이 나타나면 상의하십시오.", "")


def test_long_source_is_cut_by_line(monkeypatch):
    monkeypatch.setattr(medication_guide, "MAX_SOURCE_CHARS", 30)
    d = drug(1, source=DrugDataSource.EASY_DRUG, precautions="가" * 20 + "\n" + "나" * 20)
    assert build_drug_sources(d).caution == "가" * 20  # 최대 길이를 넘는 둘째 줄은 통째로 제외


def test_split_side_effects_permit_keeps_other_sections():
    # 약 상세(C-2)용: 이상반응 문단만 부작용으로 옮기고, 과량투여·보관 문단은 주의사항에 남김
    precautions, side = split_side_effects(DrugDataSource.PERMIT, PERMIT_TEXT, None)
    assert "속쓰림" in side and "발진" in side
    assert "속쓰림" not in precautions
    assert "어지러움" in precautions and "과량" in precautions and "습기" in precautions


def test_split_side_effects_is_not_cut(monkeypatch):
    monkeypatch.setattr(medication_guide, "MAX_SOURCE_CHARS", 30)
    long_side = "3. 이상반응\n" + "\n".join(f"{n}) 구역" + "가" * 20 for n in range(1, 4))
    _, side = split_side_effects(DrugDataSource.PERMIT, long_side, None)
    assert side.count("구역") == 3  # LLM 입력용 길이 제한(MAX_SOURCE_CHARS)을 적용하지 않음


def test_split_side_effects_drops_blank_and_edge_spaces():
    # 허가정보 원문의 빈 줄은 표에서 남은 빈 칸('\u3000')이라 빼고, 줄 앞뒤 공백도 지움 (#237 리뷰)
    text = "1. 경고\n  1) 어지러움\u3000\n\u3000\n\n3. 이상반응\n1) 구역\n\u3000"
    assert split_side_effects(DrugDataSource.PERMIT, text, None) == ("1. 경고\n1) 어지러움", "3. 이상반응\n1) 구역")


def test_split_side_effects_easy_drug_as_is():
    assert split_side_effects(DrugDataSource.EASY_DRUG, "임부는 상의하십시오.", "발진") == (
        "임부는 상의하십시오.",
        "발진",
    )
    assert split_side_effects(DrugDataSource.EASY_DRUG, None, None) == ("", "")


def test_see_doctor_source_only_lines_with_stop_or_doctor():
    # 이상반응 문단의 '투여를 중지할 것' 줄만 병원 갈 증상 원문으로 사용
    see_doctor = build_drug_sources(drug(1)).see_doctor
    assert "발진" in see_doctor
    assert "어지러움" not in see_doctor and "속쓰림" not in see_doctor


def test_consult_line_needs_symptom_word():
    # '상의' 줄은 증상 문구(나타나·생기·증상)가 같은 줄에 있을 때만 병원 갈 증상 원문으로 사용
    d = drug(
        1,
        source=DrugDataSource.EASY_DRUG,
        precautions="임부 또는 수유부는 의사 또는 약사와 상의하십시오.",
        side_effects="발진이 나타나면 의사 또는 약사와 상의하십시오.",
    )
    assert build_drug_sources(d).see_doctor == "발진이 나타나면 의사 또는 약사와 상의하십시오."


def test_no_see_doctor_source_empties_llm_see_doctor_if():
    # 병원 갈 증상 원문이 없으면 LLM이 써도 빈 목록
    d = drug(
        1,
        source=DrugDataSource.EASY_DRUG,
        precautions="임부는 상의하십시오.",
        side_effects="발진이 나타날 수 있습니다.",
    )
    llm = {
        "drugs": [
            {"drug_no": "d1", "cautions": [], "side_effects": [], "see_doctor_if": ["발진이 나면 병원에 가세요."]}
        ]
    }
    content = build_content([d], json.dumps(llm, ensure_ascii=False))
    assert content["drugs"][0]["see_doctor_if"] == []


def test_user_content_skips_drug_without_public_data():
    content = build_user_content([drug(1, public=False), drug(2)])
    assert '"drug_no": "d2"' in content  # 약 번호는 처방 약 순서 유지
    assert "처방전약1" not in content
    assert has_llm_target([drug(1, public=False)]) is False


def test_build_content_ids_sources_and_limits():
    llm = {
        "drugs": [
            {
                "drug_no": "d2",
                "cautions": ["어지러울 수 있으니 운전은 조심해 주세요.", "둘째", "셋째", "넷째(넘침)"],
                "side_effects": [{"symptom": "속쓰림", "what_to_do": "증상이 계속되면 의사·약사에게 알려 주세요."}],
                "see_doctor_if": ["발진이 나타나면 의사·약사와 상의해 주세요."],
            }
        ]
    }
    content = build_content([drug(1, public=False), drug(2)], json.dumps(llm, ensure_ascii=False))
    first, second = content["drugs"]
    assert first == {
        "prescription_item_id": 501,
        "drug_name": "처방전약1",
        "has_public_data": False,
        "cautions": [],
        "side_effects": [],
        "see_doctor_if": [],
    }
    assert [c["item_id"] for c in second["cautions"]] == ["d2-c1", "d2-c2", "d2-c3"]  # 최대 3개만 반영
    assert second["side_effects"][0]["item_id"] == "d2-s1"
    assert second["see_doctor_if"][0] == {
        "item_id": "d2-h1",
        "text": "발진이 나타나면 의사·약사와 상의해 주세요.",
        "sources": [{"drug_id": 1202, "name": "의약품 제품 허가정보: 가상정2"}],
        "check": None,
    }
    assert content["sources"] == [
        {"drug_id": 1202, "name": "의약품 제품 허가정보: 가상정2", "data_fetched_at": "2026-11-24"}
    ]


def test_no_public_drug_needs_no_llm_text():
    content = build_content([drug(1, public=False)], None)
    assert content["sources"] == []
    assert content["drugs"][0]["cautions"] == []


@pytest.mark.parametrize(
    "llm_text",
    [
        "JSON이 아님",
        # LLM이 약(d1) 누락
        json.dumps({"drugs": []}),
        # LLM이 없는 약(d9) 임의 생성
        json.dumps({"drugs": [{"drug_no": "d9", "cautions": [], "side_effects": [], "see_doctor_if": []}]}),
    ],
)
def test_build_content_rejects_wrong_shape(llm_text):
    with pytest.raises(MedicationFormatError):
        build_content([drug(1)], llm_text)


def test_apply_fallbacks_follows_table():
    # 틀린 문장만 7-1 비고 표대로 대체 (주의사항·부작용은 원문, 병원 갈 증상은 고정 문구)
    llm_text = json.dumps(
        {
            "drugs": [
                {
                    "drug_no": "d1",
                    "cautions": ["어지러울 수 있어요.", "이 약을 드시면 안 돼요."],
                    "side_effects": [{"symptom": "속쓰림", "what_to_do": "식후에 드세요."}],
                    "see_doctor_if": ["발진이 생기면 병원에 가세요."],
                }
            ]
        }
    )
    d = drug(1)
    content = build_content([d], llm_text)
    sources = build_drug_sources(d)

    apply_fallbacks(content, [d], {"d1-c2": "fallback", "d1-s1": "fallback", "d1-h1": "fallback"})

    entry = content["drugs"][0]
    assert [(c["text"], c["check"]) for c in entry["cautions"]] == [
        ("어지러울 수 있어요.", None),
        (sources.caution, "fallback"),
    ]
    side = entry["side_effects"][0]
    assert (side["symptom"], side["what_to_do"], side["check"]) == (
        sources.side_effect,
        medication_guide.FALLBACK_WHAT_TO_DO,
        "fallback",
    )
    see_doctor = entry["see_doctor_if"][0]
    assert (see_doctor["text"], see_doctor["check"]) == (medication_guide.FALLBACK_TEXT, "fallback")


def test_apply_fallbacks_uses_fixed_text_when_source_empty():
    # 원문이 비어 있으면 고정 문구로 대체 (7-1 비고)
    d = drug(1, source=DrugDataSource.EASY_DRUG, precautions="", side_effects="")
    content = {
        "drugs": [
            {
                "cautions": [{"item_id": "d1-c1", "text": "…", "check": None}],
                "side_effects": [{"item_id": "d1-s1", "symptom": "…", "what_to_do": "…", "check": None}],
                "see_doctor_if": [],
            }
        ]
    }

    apply_fallbacks(content, [d], {"d1-c1": "fallback", "d1-s1": "fallback"})

    entry = content["drugs"][0]
    assert entry["cautions"][0]["text"] == medication_guide.FALLBACK_TEXT
    assert entry["side_effects"][0]["symptom"] == medication_guide.FALLBACK_TEXT


def test_apply_fallbacks_keeps_one_item_per_field():
    # 같은 칸에서 여러 항목이 걸리면 처음 항목만 대체하고 나머지는 제외 (같은 원문 반복 방지, 7-1 비고)
    llm_text = json.dumps(
        {
            "drugs": [
                {
                    "drug_no": "d1",
                    "cautions": ["걸린 문장 1", "어지러울 수 있어요.", "걸린 문장 2"],
                    "side_effects": [
                        {"symptom": "속쓰림", "what_to_do": "걸린 문장 3"},
                        {"symptom": "구역", "what_to_do": "걸린 문장 4"},
                    ],
                    "see_doctor_if": ["걸린 문장 5", "걸린 문장 6"],
                }
            ]
        }
    )
    d = drug(1)
    content = build_content([d], llm_text)
    sources = build_drug_sources(d)
    checks = dict.fromkeys(["d1-c1", "d1-c3", "d1-s1", "d1-s2", "d1-h1", "d1-h2"], "fallback")

    apply_fallbacks(content, [d], checks)

    entry = content["drugs"][0]
    assert [(c["item_id"], c["text"], c["check"]) for c in entry["cautions"]] == [
        ("d1-c1", sources.caution, "fallback"),
        ("d1-c2", "어지러울 수 있어요.", None),
    ]
    assert [(s["item_id"], s["symptom"], s["check"]) for s in entry["side_effects"]] == [
        ("d1-s1", sources.side_effect, "fallback"),
    ]
    assert [(h["item_id"], h["text"], h["check"]) for h in entry["see_doctor_if"]] == [
        ("d1-h1", medication_guide.FALLBACK_TEXT, "fallback"),
    ]


class RecordingClient:
    """complete()에 넘긴 인자만 기록하는 가짜 LLM 클라이언트."""

    def __init__(self):
        self.calls = []

    async def complete(self, **kwargs):
        self.calls.append(kwargs)
        return "{}"


async def test_writer_sends_default_effort_max_tokens_and_timeout():
    # Haiku high는 생각 토큰까지 들어가서 상한과 호출 제한을 같이 늘림 (12/19 측정)
    client = RecordingClient()
    await MedicationWriter(client).write([drug(1)], user_id=None)
    call = client.calls[0]
    assert (call["effort"], call["max_tokens"], call["timeout"]) == ("high", 16000, 60.0)


async def test_writer_sends_given_effort_max_tokens_and_timeout():
    client = RecordingClient()
    await MedicationWriter(client, effort="max", max_tokens=8000, timeout=120).write([drug(1)], user_id=None)
    call = client.calls[0]
    assert (call["effort"], call["max_tokens"], call["timeout"]) == ("max", 8000, 120)


class AnsweringClient:
    """보낸 약마다 주의할 점 하나를 답하는 가짜 클라이언트. broken에 든 약이 있는 호출은 약을 빼고 답합니다."""

    def __init__(self, *, broken=()):
        self.sent = []
        self.running = self.most_running = 0
        self.broken = set(broken)

    async def complete(self, *, user_content, **kwargs):
        numbers = [d["drug_no"] for d in json.loads(user_content.split("\n", 1)[1])]
        self.sent.append(numbers)
        self.running += 1
        self.most_running = max(self.most_running, self.running)
        await asyncio.sleep(0.01)
        self.running -= 1
        rows = [
            {"drug_no": no, "cautions": [f"{no} 주의"], "side_effects": [], "see_doctor_if": []}
            for no in numbers
            if no not in self.broken
        ]
        return json.dumps({"drugs": rows}, ensure_ascii=False)


@pytest.mark.parametrize(
    ("count", "sizes"), [(1, [1]), (2, [2]), (3, [1, 2]), (4, [2, 2]), (5, [1, 2, 2]), (8, [2] * 4), (20, [2] * 10)]
)
def test_split_for_calls_sizes(count, sizes):
    # 생각 토큰까지 max_tokens 안에 들어가게 한 번에 최대 2개, 묶음 크기는 비슷하게
    groups = split_for_calls([drug(n) for n in range(1, count + 1)])
    assert [sum(d.has_public_data for d in group) for group in groups] == sizes


async def test_writer_splits_many_drugs_and_keeps_order():
    # 공공데이터 없는 약(d2)은 개수에서 빼고, 나눠 불러도 약 번호와 순서가 그대로
    drugs = [drug(1), drug(2, public=False), *[drug(n) for n in range(3, 10)]]
    client = AnsweringClient()

    content = build_content(drugs, await MedicationWriter(client).write(drugs, user_id=None))

    assert sorted(client.sent) == [["d1", "d3"], ["d4", "d5"], ["d6", "d7"], ["d8", "d9"]]
    assert client.most_running == 4  # 차례로가 아니라 동시에 호출
    assert [d["prescription_item_id"] for d in content["drugs"]] == list(range(501, 510))
    assert [[c["text"] for c in d["cautions"]] for d in content["drugs"]] == [
        [] if n == 2 else [f"d{n} 주의"] for n in range(1, 10)
    ]


async def test_writer_calls_once_up_to_limit():
    drugs = [drug(1), drug(2)]
    client = AnsweringClient()
    await MedicationWriter(client).write(drugs, user_id=None)
    assert client.sent == [["d1", "d2"]]


async def test_writer_rejects_when_one_group_misses_drug():
    # 한 묶음이라도 약이 빠지면 형식 오류 (그 가이드는 failed, 7-7)
    with pytest.raises(MedicationFormatError):
        await MedicationWriter(AnsweringClient(broken=["d8"])).write([drug(n) for n in range(1, 9)], user_id=None)


async def test_writer_stops_other_call_when_one_fails():
    # 한 묶음이 실패하면 그 예외를 그대로 올리고, 끝나지 않은 다른 호출은 멈춤
    stopped = []

    class FailingClient:
        async def complete(self, *, user_content, **kwargs):
            if '"d1"' in user_content:
                raise LlmCallFailed("api")
            try:
                await asyncio.sleep(10)
            except asyncio.CancelledError:
                stopped.append(True)
                raise

    with pytest.raises(LlmCallFailed):
        await MedicationWriter(FailingClient()).write([drug(n) for n in range(1, 5)], user_id=None)
    await asyncio.sleep(0)
    assert stopped == [True]
