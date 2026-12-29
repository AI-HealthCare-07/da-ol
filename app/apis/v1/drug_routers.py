"""약 검색 API (명세 6장). 담당: 채민

검색은 `app/repositories/drug_repository.py`의 DrugRepository.search()이고, OCR 약품 매칭(match)도 같은 검색을 씁니다.
성분명 검색(by_ingredient)은 이 API에서만 켭니다(명세 6장, #112).
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Query, status
from pydantic import AfterValidator
from pydantic_core import PydanticCustomError

from app.dependencies.security import get_request_user
from app.dtos.drugs import DrugSearchResponse
from app.models.users import User
from app.repositories.drug_repository import DrugRepository

drug_router = APIRouter(prefix="/drugs", tags=["drugs"])

Q_MIN_LENGTH = 1
Q_MAX_LENGTH = 50  # 공백을 뺀 글자 수 (명세 6장)


def check_query_length(q: str) -> str:
    """q는 공백을 뺀 1~50자. 어기면 기존 문구표(string_too_short·string_too_long)대로 칸별 문구가 나가고,
    AfterValidator로 붙여서 limit 같은 다른 칸 에러와 한 번에 내려갑니다(1-1 VALIDATION_ERROR)."""
    length = len("".join(q.split()))
    if length < Q_MIN_LENGTH:
        raise PydanticCustomError("string_too_short", "q too short", {"min_length": Q_MIN_LENGTH})
    if length > Q_MAX_LENGTH:
        raise PydanticCustomError("string_too_long", "q too long", {"max_length": Q_MAX_LENGTH})
    return q


@drug_router.get("", status_code=status.HTTP_200_OK, response_model=DrugSearchResponse)
async def search_drugs(
    _user: Annotated[User, Depends(get_request_user)],
    q: Annotated[str, Query(description="약품명 또는 성분명. 공백을 뺀 1~50자"), AfterValidator(check_query_length)],
    limit: Annotated[int, Query(ge=1, le=20)] = 10,
) -> DrugSearchResponse:
    """약 검색. OCR 매칭 후보는 `limit=3`, 직접 입력 검색은 기본 10 (OCR-005, MED-001, B-1·B-2)

    직접 입력에서 고르는 검색이라 먹는 약이 아닌 약(`is_oral=false`)은 뺍니다. 결과가 없으면 `{"items": []}`.
    상품명 결과 뒤에 성분명 결과(`matched_by=ingredient`)를 붙입니다.
    """
    items = await DrugRepository().search(q, limit, oral_only=True, by_ingredient=True)
    return DrugSearchResponse(items=items)
