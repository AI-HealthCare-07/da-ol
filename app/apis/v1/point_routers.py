"""포인트 내역·꽃 상점 API (명세 7-H, 2차, REQ-MED-022·023). 담당: 설아"""

from typing import Annotated

from fastapi import APIRouter, Depends, status
from tortoise.transactions import in_transaction

from app.core.exceptions import AppError, ErrorCode
from app.dependencies.security import get_request_user
from app.dtos.points import PointsResponse, PurchaseResponse, ShopItemsResponse
from app.models.users import User
from app.services import point_service

point_router = APIRouter(prefix="/points", tags=["points"])
shop_router = APIRouter(prefix="/shop", tags=["shop"])


@point_router.get("/me", response_model=PointsResponse, status_code=status.HTTP_200_OK)
async def get_my_points(user: Annotated[User, Depends(get_request_user)]) -> PointsResponse:
    """지금 포인트와 최근 순 내역 50개 (MED-022, A-6). 조회만 해서 트랜잭션 없이 읽습니다."""
    return await point_service.get_points(None, user.id)


@shop_router.get("/items", response_model=ShopItemsResponse, status_code=status.HTTP_200_OK)
async def get_shop_items(user: Annotated[User, Depends(get_request_user)]) -> ShopItemsResponse:
    """꽃 상점 상품·잔액·다음에 키울 꽃 (MED-023, A-5)."""
    return await point_service.list_shop_items(None, user.id)


@shop_router.post(
    "/items/{flower_type_id}/purchase", response_model=PurchaseResponse, status_code=status.HTTP_201_CREATED
)
async def purchase_shop_item(flower_type_id: int, user: Annotated[User, Depends(get_request_user)]) -> PurchaseResponse:
    """포인트로 상품 사기 (MED-023, A-5 구매 확인 팝업). 한 트랜잭션으로 커밋합니다."""
    try:
        async with in_transaction() as conn:
            return await point_service.purchase(conn, user.id, flower_type_id)
    except point_service.ShopItemNotFoundError:
        raise AppError(status.HTTP_404_NOT_FOUND, ErrorCode.NOT_FOUND, "상품을 찾을 수 없어요") from None
    except point_service.ItemAlreadyOwnedError:
        raise AppError(status.HTTP_409_CONFLICT, ErrorCode.ITEM_ALREADY_OWNED, "이미 가진 꽃이에요") from None
    except point_service.ItemNotAvailableError:
        raise AppError(status.HTTP_409_CONFLICT, ErrorCode.ITEM_NOT_AVAILABLE, "지금은 살 수 없는 상품이에요") from None
    except point_service.PointsNotEnoughError:
        raise AppError(status.HTTP_409_CONFLICT, ErrorCode.POINTS_NOT_ENOUGH, "포인트가 모자라요") from None
