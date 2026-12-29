"""GET /drugs: 응답 모양({"items": [...]}·ERD 칸 이름), 먹는 약만, q·limit 입력 검사(1-1 VALIDATION_ERROR)."""

from httpx import ASGITransport, AsyncClient
from tortoise.contrib.test import TestCase

from app.core.exceptions import ErrorCode
from app.dependencies.security import get_request_user
from app.main import app
from app.models.users import User
from app.tests.drug.test_drug_repository import add_drug

URL = "/api/v1/drugs"
ITEM_KEYS = {
    "drug_id",
    "item_name",
    "ingredient_name",
    "company",
    "is_oral",
    "has_public_data",
    "matched_by",
    "similarity",
}


async def get(params: dict):
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        return await client.get(URL, params=params)


class DrugSearchApiTest(TestCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        app.dependency_overrides[get_request_user] = lambda: User(id=1)
        self.d5 = await add_drug("1", "가상정5밀리그램(가상성분)")
        self.d10 = await add_drug("2", "가상정10밀리그램(가상성분)")
        self.ointment = await add_drug("3", "가상연고", is_oral=False)

    async def asyncTearDown(self):
        app.dependency_overrides.pop(get_request_user, None)
        await super().asyncTearDown()

    async def test_response_shape(self):
        response = await get({"q": "가상정 5mg"})

        assert response.status_code == 200
        body = response.json()
        assert set(body) == {"items"}  # 자동완성: page·size·total 없음
        first = body["items"][0]
        assert set(first) == ITEM_KEYS
        assert first["drug_id"] == self.d5.id
        assert first["matched_by"] == "exact" and first["similarity"] == 1.0
        assert [it["matched_by"] for it in body["items"][1:]] == ["similar"]  # 가상정10mg는 이름이 비슷해서 뒤에

    async def test_only_oral_drugs(self):
        body = (await get({"q": "가상연고"})).json()
        assert body == {"items": []}

    async def test_ingredient_search(self):
        # 성분명 검색(2차, #112): 상품명 결과 뒤에 matched_by=ingredient로 붙음. 먹는 약만
        other = await add_drug("4", "햇살정", ingredient_name="가상성분")
        body = (await get({"q": "가상성분"})).json()

        # 모두 단일 성분·같은 일치 정도라 상품명이 짧은 순(햇살정 → 가상정5mg → 가상정10mg), 연고는 빠짐
        assert [it["drug_id"] for it in body["items"]] == [other.id, self.d5.id, self.d10.id]
        assert {it["matched_by"] for it in body["items"]} == {"ingredient"}

    async def test_no_result_is_empty_list(self):
        response = await get({"q": "햇살시럽"})
        assert response.status_code == 200 and response.json() == {"items": []}

    async def test_limit(self):
        body = (await get({"q": "가상정", "limit": 1})).json()
        assert len(body["items"]) == 1

    async def test_query_validation(self):
        cases = [
            ({"q": "   "}, "q", "1자 이상 입력해 주세요"),  # 공백만
            ({"q": "가" * 51}, "q", "50자 이하로 입력해 주세요"),
            ({"q": "가상정", "limit": 21}, "limit", "20 이하로 입력해 주세요"),
            ({"q": "가상정", "limit": 0}, "limit", "1 이상으로 입력해 주세요"),
            ({}, "q", "필수 항목이에요"),
        ]
        for params, field, message in cases:
            response = await get(params)
            assert response.status_code == 422, params
            body = response.json()
            assert body["code"] == ErrorCode.VALIDATION_ERROR
            assert body["fields"] == {field: message}, params

    async def test_q_and_limit_errors_come_together(self):
        # 다른 API처럼 틀린 칸을 한 번에 모두 내려줌(q 검사가 라우터 안에서 따로 돌면 limit만 나옴)
        cases = [
            ({"q": "", "limit": 50}, {"q": "1자 이상 입력해 주세요", "limit": "20 이하로 입력해 주세요"}),
            ({"q": "가" * 51, "limit": 0}, {"q": "50자 이하로 입력해 주세요", "limit": "1 이상으로 입력해 주세요"}),
        ]
        for params, fields in cases:
            response = await get(params)
            assert response.status_code == 422, params
            assert response.json()["fields"] == fields, params

    async def test_spaces_do_not_count_toward_50(self):
        # 공백을 뺀 50자는 통과
        response = await get({"q": " ".join("가" * 50)})
        assert response.status_code == 200
