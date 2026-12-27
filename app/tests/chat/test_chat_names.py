"""챗봇 약 이름 찾기 (`mention_names()`, API 명세서 7-6 ③·⑧). DB 없이 가상 약으로 확인합니다."""

import pytest

from app.services.chat_service import CurrentDrug, mention_names


def names_of(ingredient: str) -> set[str]:
    return mention_names(CurrentDrug(name="가상정", ingredient_name=ingredient, summary="", dose_times=[], drug=None))


@pytest.mark.parametrize(
    ("ingredient", "name"),
    [
        ("암로디핀베실산염", "암로디핀"),
        ("아토르바스타틴칼슘삼수화물", "아토르바스타틴"),
        ("암로디핀캄실산염", "암로디핀"),  # 아모잘탄 (#305 리뷰)
        ("클로피도그렐황산수소염", "클로피도그렐"),  # 플라빅스
        ("다파글리플로진프로판디올수화물", "다파글리플로진"),  # 포시가
        ("올메사르탄메독소밀", "올메사르탄"),
        ("칸데사르탄실렉세틸", "칸데사르탄"),
        ("에스시탈로프람옥살산염", "에스시탈로프람"),  # 렉사프로
    ],
)
def test_salt_suffix_removed(ingredient, name):
    assert name in names_of(ingredient)


@pytest.mark.parametrize(
    ("ingredient", "name", "not_name"),
    [
        ("인산수소칼슘수화물", "인산수소칼슘", "인산수소"),  # 무기염 (#305 리뷰)
        ("수산화마그네슘", "수산화마그네슘", "수산화"),
        ("글루콘산칼슘", "글루콘산칼슘", "글루콘산"),
        ("아세트산칼슘", "아세트산칼슘", "아세트산"),
    ],
)
def test_inorganic_salt_kept(ingredient, name, not_name):
    names = names_of(ingredient)
    assert name in names
    assert not_name not in names
