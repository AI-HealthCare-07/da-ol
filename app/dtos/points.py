"""포인트 내역·꽃 상점·다음에 키울 꽃 응답 모양 (명세 7-H, REQ-MED-022·023). 담당: 설아"""

import datetime as dt

from pydantic import BaseModel

from app.models.enums import PointReason


class PointLogRow(BaseModel):
    point_log_id: int
    date: dt.date  # point_logs.log_date
    reason: PointReason
    amount: int  # + 적립 / − 사용·취소
    balance_after: int
    item_name: str | None  # 구매일 때만 상품 이름


class PointsResponse(BaseModel):
    point_balance: int
    logs: list[PointLogRow]  # 최근 순 50개


class ShopItem(BaseModel):
    flower_type_id: int
    code: str
    name: str
    image_path: str
    price_points: int | None  # 기본 꽃은 None
    is_default: bool
    owned: bool  # 기본 꽃이거나 산 것
    purchasable: bool  # 안 가졌고, 잠금 없고, 포인트가 충분함
    points_short: int  # 가격 − 잔액 (0 이상)
    lock_reason: str | None  # 해금 조건을 못 채웠을 때 화면 문장


class ShopItemsResponse(BaseModel):
    point_balance: int
    next_flower_type_id: int | None
    items: list[ShopItem]


class PurchaseResponse(BaseModel):
    user_item_id: int
    flower_type_id: int
    point_balance: int


class NextFlowerRequest(BaseModel):
    flower_type_id: int | None  # 기본 꽃으로 되돌리려면 기본 꽃 id 또는 None


class NextFlowerResponse(BaseModel):
    next_flower_type_id: int | None  # 기본 꽃이면 None
