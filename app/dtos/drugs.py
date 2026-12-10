"""약 검색 API 응답 (명세 6장 GET /drugs). 칸 이름은 ERD drugs 컬럼 그대로(4장 4-9 #20)."""

from enum import StrEnum

from pydantic import BaseModel


class MatchedBy(StrEnum):
    EXACT = "exact"  # 정규화한 이름이 같음
    PREFIX = "prefix"  # 정규화한 이름이 검색어로 시작
    SIMILAR = "similar"  # pg_trgm 유사도가 기준 이상
    INGREDIENT = "ingredient"  # 성분 하나가 검색어로 시작 (GET /drugs만, 상품명 결과 뒤, #112)


class DrugSearchItem(BaseModel):
    drug_id: int
    item_name: str
    ingredient_name: str | None
    company: str | None
    is_oral: bool | None
    has_public_data: bool = True  # drugs 테이블에서 찾은 약이라 항상 true (5장 has_public_data)
    matched_by: MatchedBy
    similarity: float


class DrugSearchResponse(BaseModel):
    """자동완성이라 목록 규칙(page·size·total)의 예외로 items만 돌려줍니다(명세 1번)."""

    items: list[DrugSearchItem]
