"""회원 이름은 줄 위치와 상관없이 가리기 (#165, PR #198 리뷰 6, NFR-004).

이름 가리기는 같은 줄의 '성명'·'님 귀하' 같은 표지에 기대서, 종이를 90° 돌려 찍은 사진처럼
이름이 혼자 한 줄이 되거나 단어 순서가 뒤집히면 이름이 그대로 Claude로 갔습니다.
로그인한 회원의 이름(User.name)이 있으면 OCR 글자 어디에 나오든 한 번 더 가립니다.

실제 응답은 fixtures/clova/photos(인쇄한 테스트 처방을 휴대폰으로 찍은 사진 = 가상 데이터)입니다.
"""

import json
from dataclasses import replace
from pathlib import Path

import pytest

import app.services.scan_service as sp
from app.services.clova_ocr import parse_clova_response
from app.services.text_rules import find_name_spans
from app.tests.scan.fakes import W, make_deps, run

PHOTOS = Path(__file__).parent / "fixtures" / "clova" / "photos"
# 종이를 90° 돌려 찍어 표지 방식으로는 '김다올'이 남던 사진(채팅 첨부 2장 + 아이폰 원본 2장)
PAPER90 = ["case11_paper90", "case12_paper90", "case11_ip_paper90", "case12_ip_paper90"]


def photo_lines(name: str) -> list[sp.OcrLine]:
    data = json.loads((PHOTOS / f"{name}_clova_raw.json").read_text(encoding="utf-8"))
    return [replace(ln, page_no=1) for ln in parse_clova_response(data)]  # run_scan_job과 같은 순서


def nospace(s: str) -> str:
    return "".join(s.split())


# ---------------------------------------------------------------------------
# find_name_spans
# ---------------------------------------------------------------------------
def test_name_spans_ignore_spaces_and_find_every_place():
    text = "김다올 교부번호: 환자 김 다 올"
    spans = find_name_spans(text, "김다올")
    assert [text[s:e] for s, e, _ in spans] == ["김다올", "김 다 올"]
    assert {t for _, _, t in spans} == {"[이름]"}


@pytest.mark.parametrize("name", [None, "", " ", "김"])
def test_name_spans_skip_empty_or_one_letter_name(name):
    # 한 글자 이름은 '김밥'처럼 다른 낱말까지 가릴 수 있어 쓰지 않음(표지 방식만)
    assert find_name_spans("김다올 김밥", name) == []


# ---------------------------------------------------------------------------
# mask_lines(user_name=...)
# ---------------------------------------------------------------------------
def test_name_alone_in_line_masked_only_with_user_name():
    lines = [sp.make_line(1, 0, [W("조제일자:", 0.99)]), sp.make_line(1, 1, [W("김다올", 0.98)])]
    assert sp.mask_lines(lines)[1].text == "김다올"  # 표지 없음 → 지금까지는 그대로
    masked = sp.mask_lines(lines, user_name="김다올")
    assert masked[1].text == "[이름]"
    assert masked[1].words[0].confidence == 0.98  # 신뢰도는 그대로


def test_name_split_over_words_and_reversed_order():
    line = sp.make_line(1, 0, [W("김", 0.9), W("다올", 0.9), W("교부번호:", 0.9), W("환자성명:", 0.9)])
    assert sp.mask_lines([line], user_name="김다올")[0].text == "[이름] 교부번호: 환자성명:"


def test_labeled_name_not_masked_twice():
    line = sp.make_line(1, 0, [W("성명", 0.99), W("김다올", 0.95), W("010-1234-5678", 0.9)])
    assert sp.mask_lines([line], user_name="김다올")[0].text == "성명 [이름] [연락처]"


def test_other_names_still_masked_by_label():
    # 가족 처방처럼 회원과 다른 이름도 지금처럼 표지 방식으로 가림
    line = sp.make_line(1, 0, [W("성명:", 0.99), W("홍길동", 0.95)])
    assert sp.mask_lines([line], user_name="김다올")[0].text == "성명: [이름]"


# ---------------------------------------------------------------------------
# 실제 CLOVA 응답: 종이 90° 사진
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("name", PAPER90)
def test_real_paper90_name_masked_with_user_name(name):
    lines = photo_lines(name)
    without = nospace(" ".join(ln.text for ln in sp.mask_lines(lines)))
    assert "김다올" in without  # 표지 방식만으로는 남음(이 테스트가 의미 있는지 확인)

    masked = sp.mask_lines(lines, user_name="김다올")
    joined = nospace(" ".join(ln.text for ln in masked))
    assert "김다올" not in joined and "[이름]" in joined
    assert [ln.line_idx for ln in masked] == [ln.line_idx for ln in lines]


# ---------------------------------------------------------------------------
# run_scan_job: 문서 주인의 이름을 넘김
# ---------------------------------------------------------------------------
class NameAloneOcr:
    async def read_page(self, image):
        lines = [sp.make_line(0, 0, [W("가상내과의원", 0.97)]), sp.make_line(0, 1, [W("김다올", 0.98)])] + [
            sp.make_line(0, 2, [W("가상정5mg", 0.91), W("1정", 0.95), W("3", 0.9), W("5", 0.9)])
        ]
        return lines


def test_job_masks_owner_name_before_save_and_llm():
    deps = make_deps(ocr=NameAloneOcr())
    deps.repo.owner_name_value = "김다올"
    run(sp.run_scan_job(deps, 42))

    saved = " ".join(w for d in deps.repo.lines for w, _ in d["words"])
    sent = "\n".join(deps.llm.seen[0])
    assert "김다올" not in saved and "김다올" not in sent
    assert "[이름]" in sent


def test_job_without_owner_name_keeps_label_rules_only():
    deps = make_deps(ocr=NameAloneOcr())  # User.name이 NULL인 회원
    run(sp.run_scan_job(deps, 42))
    assert "김다올" in "\n".join(deps.llm.seen[0])
