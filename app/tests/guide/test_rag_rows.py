"""RAG 근거 자료 줄 만들기 (`scripts/rag/build_rag_rows.py`). 네트워크 없이 가상 문단으로 확인합니다."""

from scripts.rag.build_rag_rows import CHUNK_MAX, clean_paragraphs, make_chunks, paragraphs_of, split_long, to_document

PRESS = [
    "보 도 자 료",
    "배 포",
    "식약처 식생활영양안전정책과",
    "오영진 과장(043-719-2252)",
    "건강한 식생활을 실천해요!",
    "□ 식품의약품안전처는 식생활지침을 발표하였다.",
    "============",
    "[ 식품 및 영양섭취 관련 지침 ]",
    "1. 덜 짜게, 덜 달게, 덜 기름지게 먹자",
    "담당 김수현(043-719-2262)",
]


def test_paragraphs_of_reads_p_text_only():
    page = "<style>p{}</style><p><span>덜 </span><span>짜게</span></p><script>var a='<p>x</p>'</script><p> </p><p>물&middot;채소</p>"
    assert paragraphs_of(page) == ["덜 짜게", "물·채소"]


def test_clean_paragraphs_drops_press_header_and_contacts():
    assert clean_paragraphs(PRESS) == [
        "□ 식품의약품안전처는 식생활지침을 발표하였다.",
        "[ 식품 및 영양섭취 관련 지침 ]",
        "1. 덜 짜게, 덜 달게, 덜 기름지게 먹자",
    ]


def test_clean_paragraphs_keeps_news_without_header():
    assert clean_paragraphs(["정부가 9가지 수칙을 제시했다.", "물을 충분히 마시자."]) == [
        "정부가 9가지 수칙을 제시했다.",
        "물을 충분히 마시자.",
    ]


def test_clean_paragraphs_drops_contact_table():
    paragraphs = [
        "□ 본문",
        "담당 부서",
        "<총괄>",
        "식생활영양안전정책과",
        "책임자",
        "홍길동",
        "<협조>",
        "의약품관리과",
        "담당자",
        "김철수",
        "붙임 1",
        "붙임 내용",
    ]
    assert clean_paragraphs(paragraphs) == ["□ 본문", "붙임 1", "붙임 내용"]


def test_make_chunks_sets_section_and_numbers():
    chunks = make_chunks(clean_paragraphs(PRESS))
    assert chunks == [
        {"chunk_no": 1, "section": None, "content": "□ 식품의약품안전처는 식생활지침을 발표하였다."},
        {
            "chunk_no": 2,
            "section": "[ 식품 및 영양섭취 관련 지침 ]",
            "content": "1. 덜 짜게, 덜 달게, 덜 기름지게 먹자",
        },
    ]


def test_make_chunks_starts_new_chunk_over_size():
    chunks = make_chunks(["가" * 300, "나" * 300])
    assert [c["content"] for c in chunks] == ["가" * 300, "나" * 300]


def test_make_chunks_keeps_sentence_starting_with_attachment_as_content():
    # `.`·`!`·`?`로 끝나는 `붙임` 행은 본문, 끝나지 않는 행은 제목 (#262 리뷰)
    long_body = (
        "붙임 자료와 같이 고혈압 예방을 위해 싱겁게 먹고, 매일 30분 이상 걷기 등 신체활동을 꾸준히 하는 것이 좋습니다."
    )
    short_body = "붙임 자료를 참고해 주세요."
    title = "붙임. 식생활 실천 점검표(체크리스트)(3종) 및 식생활 평가 결과"
    chunks = make_chunks(clean_paragraphs(["□ 본문", long_body, short_body, title, "가"]))
    assert chunks == [
        {"chunk_no": 1, "section": None, "content": f"□ 본문\n{long_body}\n{short_body}"},
        {"chunk_no": 2, "section": title, "content": "가"},
    ]


def test_split_long_cuts_at_sentence_end():
    paragraph = " ".join(["가" * 99 + "."] * 10)
    parts = split_long(paragraph)
    assert len(paragraph) > CHUNK_MAX and len(parts) > 1
    assert all(part.endswith(".") for part in parts)
    assert " ".join(parts) == paragraph


def test_to_document_uses_source_row():
    source = {
        "제목": "식생활지침 발표",
        "기관": "식품의약품안전처",
        "발표일": "2021.04.14",
        "링크": "https://www.korea.kr/briefing/pressReleaseView.do?newsId=1",
    }
    document = to_document(source, PRESS)
    assert document["source_type"] == "guideline"
    assert document["published_at"] == "2021-04-14"
    assert document["publisher"] == "식품의약품안전처"
    assert len(document["chunks"]) == 2
