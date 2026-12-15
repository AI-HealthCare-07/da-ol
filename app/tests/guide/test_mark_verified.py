"""'출처 확인됨' 표시 mark_verified() (VERI-006 2차, 명세 7-1 비고) 테스트. DB를 쓰지 않는 순수 함수입니다."""

from app.services.medication_guide import MedicationDrug, mark_verified

DRUG = MedicationDrug(prescription_item_id=502, drug_name="가상캡슐", has_public_data=True, drug_id=1203)
UNMATCHED = MedicationDrug(prescription_item_id=503, drug_name="모르는정", has_public_data=False)


def _item(item_id, sources, check=None):
    return {"item_id": item_id, "text": "…", "sources": sources, "check": check}


def _src(drug_id):
    return {"drug_id": drug_id, "name": "의약품개요정보(e약은요): 가상캡슐"}


def _content(*entries):
    return {"drugs": list(entries), "sources": []}


def _entry(cautions=(), side_effects=(), see_doctor_if=()):
    return {"cautions": list(cautions), "side_effects": list(side_effects), "see_doctor_if": list(see_doctor_if)}


def _checks(content):
    return {
        item["item_id"]: item["check"]
        for entry in content["drugs"]
        for section in ("cautions", "side_effects", "see_doctor_if")
        for item in entry[section]
    }


def test_marks_passed_items_with_own_drug_source():
    content = _content(
        _entry(
            cautions=[_item("d1-c1", [_src(1203)])],
            side_effects=[_item("d1-s1", [_src(1203)])],
            see_doctor_if=[_item("d1-h1", [_src(1203)])],
        )
    )

    assert _checks(mark_verified(content, [DRUG])) == {"d1-c1": "verified", "d1-s1": "verified", "d1-h1": "verified"}


def test_keeps_fallback_empty_sources_and_other_drug_sources():
    content = _content(
        _entry(
            cautions=[
                _item("d1-c1", [_src(1203)], check="fallback"),
                _item("d1-c2", []),
                _item("d1-c3", [_src(1203), _src(9999)]),
            ]
        )
    )

    assert _checks(mark_verified(content, [DRUG])) == {"d1-c1": "fallback", "d1-c2": None, "d1-c3": None}


def test_skips_drug_without_public_data():
    content = _content(_entry(cautions=[_item("d1-c1", [_src(1203)])]), _entry(cautions=[_item("d2-c1", [_src(None)])]))

    assert _checks(mark_verified(content, [DRUG, UNMATCHED])) == {"d1-c1": "verified", "d2-c1": None}
