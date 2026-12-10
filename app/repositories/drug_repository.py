"""약 검색 — scan_service.DrugCatalog의 Tortoise 구현이자 GET /drugs의 검색 함수. 담당: AI A 채민

OCR 약품 매칭(match)과 직접 입력 약 검색(GET /drugs → search)이 같은 검색을 씁니다(명세 6장 GET /drugs 비고).

검색 순서 (명세 6장)
1. 검색어를 normalize_drug_name()으로 정규화합니다(공백·괄호 제거, 단위 표기 맞추기).
2. drugs.item_name_norm과 비교해 정확 일치(exact) → 앞부분 일치(prefix) → 이름 유사도(similar, pg_trgm) 순으로 정렬합니다.
   같은 단계 안에서는 유사도가 높은 순, 같으면 이름이 짧은 순입니다.
3. 유사도 기준은 SIMILARITY_THRESHOLD(0.35, 테스트 처방 매칭률 측정 후 12/1 회의에서 확정, #124)입니다.
4. by_ingredient=True(GET /drugs)면 상품명 결과가 limit보다 적을 때 남은 자리를 성분명 결과(matched_by=ingredient)로
   채웁니다(2차, #112). 쉼표로 나눈 성분 중 하나가 검색어로 시작하면 걸리고, 단일 성분 약 → word_similarity →
   짧은 이름 순입니다. 상품명 결과를 모두 담은 뒤에만 붙이므로 상품명 결과와 순서는 바뀌지 않고, 이미 담은 약은 뺍니다.
   OCR 매칭(match)은 상품명만 찾습니다.

인덱스: item_name_norm에 pg_trgm GIN 인덱스가 있어서(init 마이그레이션) `%` 연산자와 `LIKE '앞부분%'`가 인덱스를 탑니다.
ingredient_name에도 pg_trgm GIN 인덱스가 있어서(5번 마이그레이션) 성분 앞부분 ILIKE 두 개가 인덱스를 탑니다.
`%`는 DB 설정 pg_trgm.similarity_threshold(기본 0.3) 이상만 고르므로, 기준을 0.3보다 낮추면 `%` 없이
similarity()만으로 거릅니다(인덱스를 못 타서 느려질 수 있음).

매칭률 측정 등 스크립트에서 부를 때는 Tortoise를 초기화한 뒤 `await DrugRepository().match("약 이름")`을 부르면 됩니다.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any

from app.dtos.drugs import DrugSearchItem, MatchedBy
from app.dtos.scan import DrugCandidate, DrugMatch, MatchStatus
from app.models.drugs import Drug
from app.services.text_rules import normalize_drug_name

SIMILARITY_THRESHOLD = 0.35  # 명세 6장. 0.3은 없는 약에 다른 약이 붙는 오탐이 있어 0.35로 확정(12/1 회의, #124)
TRGM_DEFAULT_THRESHOLD = 0.3  # pg_trgm.similarity_threshold 기본값 (`%` 연산자의 기준)
MATCH_CANDIDATES = 3  # OCR 매칭 후보 수 (DrugMatch.candidates 최대 3개)


def escape_like(text: str) -> str:
    """LIKE 패턴용으로 \\, %, _를 글자 그대로 비교하게 바꿉니다('가%'가 '가'로 시작하는 모든 약에 걸리지 않게)."""
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def build_search_sql(*, oral_only: bool, threshold: float) -> str:
    """$1 정규화한 검색어, $2 앞부분 LIKE 패턴, $3 유사도 기준, $4 개수."""
    similar = "similarity(item_name_norm, $1) >= $3"
    if threshold >= TRGM_DEFAULT_THRESHOLD:
        similar = f"(item_name_norm % $1 AND {similar})"  # `%`로 GIN 인덱스를 타고, $3으로 다시 거름
    oral = " AND is_oral IS NOT FALSE" if oral_only else ""
    return f"""
        SELECT id, item_name, ingredient_name, company, is_oral, matched_by, score
        FROM (
            SELECT id, item_name, item_name_norm, ingredient_name, company, is_oral,
                CASE
                    WHEN item_name_norm = $1 THEN 'exact'
                    WHEN item_name_norm LIKE $2 THEN 'prefix'
                    ELSE 'similar'
                END AS matched_by,
                CASE WHEN item_name_norm = $1 THEN 1.0 ELSE similarity(item_name_norm, $1) END AS score
            FROM drugs
            WHERE (item_name_norm = $1 OR item_name_norm LIKE $2 OR {similar}){oral}
        ) AS found
        ORDER BY
            CASE matched_by WHEN 'exact' THEN 0 WHEN 'prefix' THEN 1 ELSE 2 END,
            score DESC,
            char_length(item_name_norm),
            id
        LIMIT $4
    """


INGREDIENT_SQL_HEAD = """
    SELECT id, item_name, ingredient_name, company, is_oral, 'ingredient' AS matched_by,
        word_similarity($1, ingredient_name) AS score
    FROM drugs
    WHERE (ingredient_name ILIKE $2 OR ingredient_name ILIKE $3)"""


def build_ingredient_sql(*, oral_only: bool, exclude_count: int) -> str:
    """$1 검색어, $2 첫 성분 앞부분 ILIKE 패턴, $3 둘째 성분부터의 앞부분 ILIKE 패턴, $4 개수, $5~ 뺄 약 id.

    성분명은 '암로디핀베실산염, 로사르탄칼륨'처럼 ', '로 이어 붙인 문자열입니다(scripts/drugs/build_drug_rows.py).
    """
    oral = " AND is_oral IS NOT FALSE" if oral_only else ""
    exclude = ""
    if exclude_count:
        exclude = " AND id NOT IN (" + ", ".join(f"${i}" for i in range(5, 5 + exclude_count)) + ")"
    return f"""{INGREDIENT_SQL_HEAD}{oral}{exclude}
        ORDER BY
            position(', ' in ingredient_name) = 0 DESC,
            score DESC,
            char_length(item_name_norm),
            id
        LIMIT $4
    """


def normalize_ingredient_query(q: str) -> str:
    """성분명 검색어: 앞뒤 공백을 지우고 가운데 공백은 하나로. 성분명에는 '은행엽 건조엑스'처럼 띄어 쓴 이름이 있어
    상품명(normalize_drug_name)처럼 공백을 다 지우지 않습니다. 대소문자는 ILIKE가 무시합니다."""
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", q)).strip()


def _to_item(row: dict[str, Any]) -> DrugSearchItem:
    return DrugSearchItem(
        drug_id=row["id"],
        item_name=row["item_name"],
        ingredient_name=row["ingredient_name"],
        company=row["company"],
        is_oral=row["is_oral"],
        matched_by=MatchedBy(row["matched_by"]),
        similarity=round(float(row["score"]), 2),
    )


class DrugRepository:
    """scan_service.DrugCatalog 구현 + GET /drugs 검색."""

    async def search(self, q: str, limit: int, *, oral_only: bool, by_ingredient: bool = False) -> list[DrugSearchItem]:
        """정확 일치 → 앞부분 일치 → 유사도 순으로 최대 limit개. by_ingredient=True면 남은 자리를 성분명 결과로 채움.

        oral_only=True(직접 입력 검색)면 먹는 약이 아닌 약(is_oral=false)을 뺍니다. 제형을 모르는 약(NULL)은
        확정 때도 막지 않으므로(명세 4장 확정 검사) 남겨 둡니다.
        """
        items: list[DrugSearchItem] = []
        norm = normalize_drug_name(q)
        if norm:  # 괄호·공백만 있는 검색어는 상품명 정규화 뒤 비어서 상품명 조회만 건너뜀(성분명은 따로 판단)
            threshold = SIMILARITY_THRESHOLD
            sql = build_search_sql(oral_only=oral_only, threshold=threshold)
            rows = await Drug._meta.db.execute_query_dict(sql, [norm, escape_like(norm) + "%", threshold, limit])
            items = [_to_item(r) for r in rows]
        if by_ingredient and len(items) < limit:
            items += await self._search_ingredient(q, limit - len(items), oral_only=oral_only, exclude=items)
        return items

    async def _search_ingredient(
        self, q: str, limit: int, *, oral_only: bool, exclude: list[DrugSearchItem]
    ) -> list[DrugSearchItem]:
        """성분 하나가 검색어로 시작하는 약(명세 6장 GET /drugs 비고). exclude는 상품명으로 이미 찾은 약."""
        term = normalize_ingredient_query(q)
        if not term or "," in term:  # 쉼표가 있으면 성분 경계(', ')를 넘어 두 성분에 걸쳐 맞을 수 있어서 찾지 않음
            return []
        pattern = escape_like(term) + "%"
        exclude_ids = [it.drug_id for it in exclude]
        sql = build_ingredient_sql(oral_only=oral_only, exclude_count=len(exclude_ids))
        rows = await Drug._meta.db.execute_query_dict(sql, [term, pattern, "%, " + pattern, limit, *exclude_ids])
        return [_to_item(r) for r in rows]

    async def match(self, drug_name: str) -> tuple[DrugMatch, bool | None]:
        """OCR 약품 매칭(명세 6-2). 정확 일치가 1개면 exact, 아니면 기준 이상 상위 3개를 candidates, 없으면 none.

        먹는 약이 아닌 약도 찾습니다. 확인 화면이 is_oral=false를 회색으로 보여 줘야 하기 때문입니다.
        is_oral은 exact일 때만 그 약의 값이고, candidates·none이면 None(회원이 고르면 PATCH에서 정해짐).
        """
        items = await self.search(drug_name, MATCH_CANDIDATES, oral_only=False)
        exact = [it for it in items if it.matched_by == MatchedBy.EXACT]
        if len(exact) == 1:
            hit = exact[0]
            return DrugMatch(status=MatchStatus.EXACT, drug_id=hit.drug_id, candidates=[]), hit.is_oral
        if items:
            candidates = [
                DrugCandidate(drug_id=it.drug_id, item_name=it.item_name, company=it.company, similarity=it.similarity)
                for it in items
            ]
            return DrugMatch(status=MatchStatus.CANDIDATES, drug_id=None, candidates=candidates), None
        return DrugMatch(status=MatchStatus.NONE, drug_id=None, candidates=[]), None

    async def get_many(self, drug_ids: list[int]) -> dict[int, tuple[str, bool | None]]:
        """{drug_id: (item_name, is_oral)}. 없는 id는 빠짐."""
        if not drug_ids:
            return {}
        rows = await Drug.filter(id__in=drug_ids).values_list("id", "item_name", "is_oral")
        return {drug_id: (name, is_oral) for drug_id, name, is_oral in rows}
