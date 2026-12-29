"""약 검색(DrugRepository) DB 테스트: 정확 일치·비슷한 이름·결과 없음, 먹는 약 거르기, 성분명 검색, OCR 매칭(match).

conftest의 테스트 DB를 씁니다(docker compose의 db가 켜져 있어야 함). pg_trgm 확장은 conftest의
generate_schemas_with_extensions가 켭니다. 테스트 DB에는 GIN 인덱스가 없지만 결과는 같아요.
"""

from datetime import date
from unittest.mock import patch

from tortoise.contrib.test import TestCase

from app.dtos.drugs import MatchedBy
from app.dtos.scan import MatchStatus
from app.models.drugs import Drug
from app.models.enums import DrugDataSource
from app.repositories import drug_repository as dr
from app.repositories.drug_repository import DrugRepository, escape_like
from app.services.text_rules import normalize_drug_name


async def add_drug(
    item_seq: str,
    item_name: str,
    *,
    is_oral: bool | None = True,
    company: str = "가상제약",
    ingredient_name: str | None = "가상성분",
) -> Drug:
    return await Drug.create(
        item_seq=item_seq,
        item_name=item_name,
        item_name_norm=normalize_drug_name(item_name),
        ingredient_name=ingredient_name,
        company=company,
        is_oral=is_oral,
        data_fetched_at=date(2026, 11, 25),
        data_source=DrugDataSource.PERMIT,
    )


def test_escape_like():
    assert escape_like("가%_\\") == "가\\%\\_\\\\"


class DrugRepositoryTest(TestCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.repo = DrugRepository()
        # 공공데이터 표기('밀리그램', 괄호 속 성분명)로 넣고 처방전 표기('5mg')로 찾습니다
        self.d5 = await add_drug("1", "가상정5밀리그램(가상성분)")
        self.d10 = await add_drug("2", "가상정10밀리그램(가상성분)")
        self.cap = await add_drug("3", "다올캡슐250밀리그램", is_oral=None)  # 제형을 모르는 약
        self.ointment = await add_drug("4", "가상연고", is_oral=False)

    # ---- search (GET /drugs) ----
    async def test_exact_match_comes_first(self):
        items = await self.repo.search("가상정 5mg", 10, oral_only=True)

        assert items[0].drug_id == self.d5.id
        assert items[0].matched_by == MatchedBy.EXACT
        assert items[0].similarity == 1.0
        assert items[0].item_name == "가상정5밀리그램(가상성분)"  # 응답은 정규화 전 이름
        assert items[0].has_public_data is True

    async def test_prefix_then_similar_order(self):
        items = await self.repo.search("가상정", 10, oral_only=True)

        assert [it.matched_by for it in items] == [MatchedBy.PREFIX, MatchedBy.PREFIX]
        assert {it.drug_id for it in items} == {self.d5.id, self.d10.id}
        assert items[0].similarity >= items[1].similarity

    async def test_similar_name_with_typo(self):
        items = await self.repo.search("다올캡술250mg", 10, oral_only=True)  # OCR이 '슐'을 '술'로 읽음

        assert [it.drug_id for it in items] == [self.cap.id]
        assert items[0].matched_by == MatchedBy.SIMILAR
        assert dr.SIMILARITY_THRESHOLD <= items[0].similarity < 1.0

    async def test_no_result(self):
        assert await self.repo.search("햇살시럽", 10, oral_only=True) == []

    async def test_brackets_only_query_returns_nothing(self):
        assert await self.repo.search("( )", 10, oral_only=True) == []

    async def test_like_wildcards_are_plain_text(self):
        # '가%'가 '가'로 시작하는 모든 약에 걸리면 안 됨
        assert await self.repo.search("가%", 10, oral_only=True) == []
        assert await self.repo.search("가_", 10, oral_only=True) == []

    async def test_oral_only_drops_non_oral_but_keeps_unknown(self):
        oral = await self.repo.search("가상", 10, oral_only=True)
        everything = await self.repo.search("가상", 10, oral_only=False)

        assert self.ointment.id not in {it.drug_id for it in oral}
        assert self.ointment.id in {it.drug_id for it in everything}
        unknown = await self.repo.search("다올캡슐", 10, oral_only=True)
        assert [it.drug_id for it in unknown] == [self.cap.id]
        assert unknown[0].is_oral is None

    async def test_limit(self):
        items = await self.repo.search("가상", 1, oral_only=False)
        assert len(items) == 1

    async def test_threshold_below_trgm_default_still_applies(self):
        # 기준을 0.3보다 낮추면 `%` 연산자 없이 similarity()로만 거름
        query = "가상환"  # 유사도 0.2~0.29
        assert await self.repo.search(query, 10, oral_only=True) == []
        with patch.object(dr, "SIMILARITY_THRESHOLD", 0.05):
            items = await self.repo.search(query, 10, oral_only=True)
        assert {it.drug_id for it in items} == {self.d5.id, self.d10.id}
        assert all(it.matched_by == MatchedBy.SIMILAR for it in items)

    # ---- match (OCR 약품 매칭) ----
    async def test_match_exact(self):
        match, is_oral = await self.repo.match("가상정5mg")

        assert match.status == MatchStatus.EXACT
        assert match.drug_id == self.d5.id
        assert match.candidates == []
        assert is_oral is True

    async def test_match_exact_non_oral_reports_is_oral_false(self):
        # 확인 화면이 회색으로 보여 줄 수 있게 먹는 약이 아닌 약도 찾음
        match, is_oral = await self.repo.match("가상 연고")
        assert match.status == MatchStatus.EXACT and match.drug_id == self.ointment.id
        assert is_oral is False

    async def test_match_candidates_when_not_exact(self):
        match, is_oral = await self.repo.match("가상정")

        assert match.status == MatchStatus.CANDIDATES
        assert match.drug_id is None
        assert {c.drug_id for c in match.candidates} == {self.d5.id, self.d10.id}
        assert all(c.company == "가상제약" for c in match.candidates)
        assert is_oral is None

    async def test_match_two_exact_names_become_candidates(self):
        # 정규화하면 이름이 같아지는 약이 여럿이면 하나로 정하지 않음(normalize_drug_name 설명)
        other = await add_drug("5", "가상정 5mg", company="다른제약")
        match, _ = await self.repo.match("가상정5mg")

        assert match.status == MatchStatus.CANDIDATES
        assert {c.drug_id for c in match.candidates[:2]} == {self.d5.id, other.id}

    async def test_match_candidates_at_most_three(self):
        for i in range(5):
            await add_drug(f"1{i}", f"가상정{i + 20}밀리그램")
        match, _ = await self.repo.match("가상정")
        assert match.status == MatchStatus.CANDIDATES
        assert len(match.candidates) == 3

    async def test_match_none(self):
        match, is_oral = await self.repo.match("햇살시럽")
        assert match.status == MatchStatus.NONE
        assert match.drug_id is None and match.candidates == []
        assert is_oral is None

    async def test_match_does_not_search_ingredient(self):
        # 성분명 검색은 GET /drugs만. OCR 매칭 후보가 같은 성분의 다른 약으로 채워지면 안 됨(명세 6장)
        match, _ = await self.repo.match("가상성분")
        assert match.status == MatchStatus.NONE

    # ---- get_many (PATCH /scans 약 바꾸기) ----
    async def test_get_many(self):
        found = await self.repo.get_many([self.d5.id, self.ointment.id, 999999])
        assert found == {self.d5.id: ("가상정5밀리그램(가상성분)", True), self.ointment.id: ("가상연고", False)}
        assert await self.repo.get_many([]) == {}


class DrugIngredientSearchTest(TestCase):
    """성분명 검색(by_ingredient=True, GET /drugs, 2차 #112). 성분명은 '성분A, 성분B'처럼 ', '로 이어 붙인 문자열."""

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.repo = DrugRepository()
        self.single = await add_drug("1", "햇살정", ingredient_name="다올디핀베실산염")
        self.combo = await add_drug("2", "햇살플러스정", ingredient_name="가상사르탄칼륨, 다올디핀베실산염")
        self.other_salt = await add_drug("3", "구름정", ingredient_name="다올디핀말레산염")
        self.middle = await add_drug("4", "바람정", ingredient_name="에다올디핀메실산염")  # 성분 중간에만 있음
        self.ointment = await add_drug("5", "햇살크림", is_oral=False, ingredient_name="다올디핀베실산염")
        self.no_ingredient = await add_drug("6", "다올디핀정", ingredient_name=None)  # 상품명으로만 걸림

    async def search(self, q: str, limit: int = 10, *, oral_only: bool = True):
        return await self.repo.search(q, limit, oral_only=oral_only, by_ingredient=True)

    async def test_ingredient_results_come_after_name_results(self):
        items = await self.search("다올디핀")

        assert items[0].drug_id == self.no_ingredient.id and items[0].matched_by == MatchedBy.PREFIX
        ingredient = items[1:]
        assert all(it.matched_by == MatchedBy.INGREDIENT for it in ingredient)
        assert {it.drug_id for it in ingredient} == {self.single.id, self.combo.id, self.other_salt.id}
        assert all(0 < it.similarity <= 1 for it in ingredient)

    async def test_single_ingredient_drugs_before_combination(self):
        ids = [it.drug_id for it in await self.search("다올디핀베실산염")]
        assert ids.index(self.single.id) < ids.index(self.combo.id)

    async def test_matches_start_of_any_ingredient_not_middle(self):
        ids = {it.drug_id for it in await self.search("가상사르탄")}
        assert ids == {self.combo.id}  # 둘째 성분이 아니라 첫 성분으로 걸림
        ids = {it.drug_id for it in await self.search("다올디핀")}
        assert self.middle.id not in ids  # '에다올디핀…'은 성분 중간이라 안 걸림

    async def test_name_hit_is_not_repeated(self):
        # 상품명으로 이미 찾은 약은 성분명 결과에 다시 넣지 않음
        dup = await add_drug("7", "다올디핀서방정", ingredient_name="다올디핀베실산염")
        items = await self.search("다올디핀")
        assert [it.drug_id for it in items].count(dup.id) == 1
        assert next(it for it in items if it.drug_id == dup.id).matched_by == MatchedBy.PREFIX

    async def test_name_results_fill_limit_first(self):
        items = await self.search("다올디핀", limit=1)
        assert [it.drug_id for it in items] == [self.no_ingredient.id]
        items = await self.search("다올디핀", limit=2)
        assert [it.matched_by for it in items] == [MatchedBy.PREFIX, MatchedBy.INGREDIENT]

    async def test_oral_only_applies_to_ingredient_results(self):
        oral = {it.drug_id for it in await self.search("다올디핀베실산염")}
        everything = {it.drug_id for it in await self.search("다올디핀베실산염", oral_only=False)}
        assert self.ointment.id not in oral
        assert self.ointment.id in everything

    async def test_off_by_default(self):
        items = await self.repo.search("다올디핀", 10, oral_only=True)
        assert [it.drug_id for it in items] == [self.no_ingredient.id]

    async def test_case_and_spaces(self):
        upper = await add_drug("8", "별빛정", ingredient_name="L-다올산, 은행엽 건조엑스")
        assert [it.drug_id for it in await self.search("l-다올")] == [upper.id]
        assert [it.drug_id for it in await self.search("  은행엽   건조")] == [upper.id]

    async def test_like_wildcards_are_plain_text(self):
        assert await self.search("다%") == []
        assert await self.search("_올디핀") == []

    async def test_bracket_prefix_ingredient(self):
        # 상품명 정규화는 괄호를 통째로 지워 비지만, 성분명은 그대로 찾음(PR #220 리뷰)
        s_form = await add_drug("9", "달빛정", ingredient_name="(S)-다올프로펜")
        assert [it.drug_id for it in await self.search("(S)")] == [s_form.id]
        assert (
            await self.repo.search("(S)", 10, oral_only=True) == []
        )  # 성분명 검색을 안 켜면(OCR 매칭 등) 그대로 빈 결과

    async def test_term_spanning_two_ingredients_is_not_a_match(self):
        # '성분A, 성분B'에서 성분 하나가 아니라 경계를 넘어 맞는 검색어는 성분 일치가 아님(PR #220 리뷰)
        assert await self.search("가상사르탄칼륨, 다올") == []
