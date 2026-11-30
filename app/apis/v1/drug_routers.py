"""약 검색 API (명세 6장). 담당: 채민

검색은 `app/repositories/drug_repository.py`의 DrugRepository.search()이고, OCR 약품 매칭(match)도 같은 검색을 씁니다.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Query, status
from fastapi.exceptions import RequestValidationError

from app.dependencies.security import get_request_user
from app.dtos.drugs import DrugSearchResponse
from app.models.users import User
from app.repositories.drug_repository import DrugRepository

drug_router = APIRouter(prefix="/drugs", tags=["drugs"])

Q_MIN_LENGTH = 1
Q_MAX_LENGTH = 50  # 공백을 뺀 글자 수 (명세 6장)


def check_query_length(q: str) -> None:
    """q는 공백을 뺀 1~50자. 어기면 1-1 VALIDATION_ERROR(422) 형식으로 칸별 문구를 줍니다."""
    length = len("".join(q.split()))
    if Q_MIN_LENGTH <= length <= Q_MAX_LENGTH:
        return
    too_short = length < Q_MIN_LENGTH
    raise RequestValidationError(
        [
            {
                "type": "string_too_short" if too_short else "string_too_long",
                "loc": ("query", "q"),
                "msg": "q length",
                "input": q,
                "ctx": {"min_length": Q_MIN_LENGTH} if too_short else {"max_length": Q_MAX_LENGTH},
            }
        ]
    )


@drug_router.get("", status_code=status.HTTP_200_OK, response_model=DrugSearchResponse)
async def search_drugs(
    _user: Annotated[User, Depends(get_request_user)],
    q: Annotated[str, Query(description="약품명. 공백을 뺀 1~50자")],
    limit: Annotated[int, Query(ge=1, le=20)] = 10,
) -> DrugSearchResponse:
    """약 검색. OCR 매칭 후보는 `limit=3`, 직접 입력 검색은 기본 10 (OCR-005, MED-001, B-1·B-2)

    직접 입력에서 고르는 검색이라 먹는 약이 아닌 약(`is_oral=false`)은 뺍니다. 결과가 없으면 `{"items": []}`.
    """
    check_query_length(q)
    items = await DrugRepository().search(q, limit, oral_only=True)
    return DrugSearchResponse(items=items)
