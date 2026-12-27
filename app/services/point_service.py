"""포인트·꽃 상점 (REQ-MED-022·023, 명세 7-H).

- flower_bloomed()·flower_wilted(): judge_flower()가 꽃을 만들고 지울 때 부르는 꽃 포인트 규칙
- get_points(): 잔액·내역 / list_shop_items(): 상점 목록 / purchase(): 구매 / set_next_flower(): 다음에 키울 꽃
- grant_demo_points(): 둘러보기 시작 포인트 (USER-014)
- 잔액은 garden_profiles.point_balance, 내역은 point_logs. 둘 다 같은 트랜잭션에서 바꿉니다.

바꾸는 함수는 커밋하지 않습니다. 부르는 쪽이 회원 행을 잠근 트랜잭션 안에서 부릅니다(두 번 눌러도 한 번만).
"""

from datetime import date, datetime

from tortoise.backends.base.client import BaseDBAsyncClient

from app.core import config
from app.dtos.points import (
    PointLogRow,
    PointsResponse,
    PurchaseResponse,
    ShopItem,
    ShopItemsResponse,
)
from app.models.enums import PointReason
from app.models.garden import DailyFlower, FlowerType, GardenProfile, PointLog, UserItem
from app.models.users import User
from app.services.daily_routine_service import routine_today

FLOWER_POINTS = 5  # 하루 꽃 완성 (REQ-MED-022)
DEMO_POINTS = 500  # 둘러보기 시작 포인트: 씨앗 3종(100+200+200P)을 모두 사 볼 수 있게 (명세 7-H)
HISTORY_LIMIT = 50  # 내역은 최근 50개, 더 보기는 3차


class ShopItemNotFoundError(Exception):
    """없는 상품"""


class ItemAlreadyOwnedError(Exception):
    """이미 산 상품이거나 기본 꽃"""


class ItemNotAvailableError(Exception):
    """계절 기간 밖이거나 해금 조건을 못 채운 상품"""


class PointsNotEnoughError(Exception):
    """잔액 < 가격"""


class NextFlowerNotOwnedError(Exception):
    """없는 상품·가지지 않은 상품·꾸미기 상품(날짜 칸에 피지 않음)을 다음 꽃으로 고름"""


async def get_or_create_profile(conn: BaseDBAsyncClient | None, user_id: int) -> GardenProfile:
    """회원의 garden_profiles 행. 없으면 만듭니다(회원 행을 잠근 상태에서 불러야 함)."""
    profile = await GardenProfile.filter(user_id=user_id).using_db(conn).first()
    if profile is None:
        profile = await GardenProfile.create(user_id=user_id, using_db=conn)
    return profile


async def next_flower_type_id(conn: BaseDBAsyncClient, user_id: int) -> int | None:
    """'다음에 키울 꽃'. 고른 적이 없으면 기본 꽃(None)."""
    ids = await GardenProfile.filter(user_id=user_id).using_db(conn).values_list("next_flower_type_id", flat=True)
    return ids[0] if ids else None


async def _add_points(
    conn: BaseDBAsyncClient | None,
    user_id: int,
    amount: int,
    reason: PointReason,
    log_date: date,
    *,
    daily_flower_id: int | None = None,
    user_item_id: int | None = None,
) -> int:
    """잔액에 amount를 더하고 내역 한 줄을 남깁니다. 잔액은 음수가 될 수 있습니다(7-H). 새 잔액을 돌려줌."""
    profile = await get_or_create_profile(conn, user_id)
    profile.point_balance += amount
    await profile.save(using_db=conn, update_fields=["point_balance", "updated_at"])
    await PointLog.create(
        user_id=user_id,
        reason=reason,
        amount=amount,
        balance_after=profile.point_balance,
        log_date=log_date,
        daily_flower_id=daily_flower_id,
        user_item_id=user_item_id,
        using_db=conn,
    )
    return profile.point_balance


async def flower_bloomed(conn: BaseDBAsyncClient, user_id: int, flower: DailyFlower, *, today: date) -> None:
    """새로 핀 꽃이 오늘 꽃이면 5P. 지난 날짜 수정으로 핀 꽃은 0P·내역 없음(REQ-MED-017 예외)."""
    if flower.log_date != today:
        return
    flower.points_awarded = FLOWER_POINTS
    await flower.save(using_db=conn, update_fields=["points_awarded"])
    await _add_points(
        conn, user_id, FLOWER_POINTS, PointReason.FLOWER_COMPLETE, flower.log_date, daily_flower_id=flower.id
    )


async def flower_wilted(conn: BaseDBAsyncClient, user_id: int, flower: DailyFlower) -> None:
    """지기 직전의 꽃이 받은 만큼 뺍니다. 0P 꽃은 내역도 없습니다. 꽃 행은 부르는 쪽이 지웁니다."""
    if flower.points_awarded <= 0:
        return
    await _add_points(conn, user_id, -flower.points_awarded, PointReason.FLOWER_CANCEL, flower.log_date)


# ---- 조회 (커밋 없음, 행을 만들지 않음) ----
async def _profile_values(conn: BaseDBAsyncClient | None, user_id: int) -> tuple[int, int | None]:
    """(잔액, 다음에 키울 꽃). 행이 없으면 (0, None)."""
    rows = (
        await GardenProfile.filter(user_id=user_id).using_db(conn).values_list("point_balance", "next_flower_type_id")
    )
    return (rows[0][0], rows[0][1]) if rows else (0, None)


async def get_point_balance(conn: BaseDBAsyncClient | None, user_id: int) -> int:
    """지금 잔액. 행이 없으면 0 (홈·화단 응답의 point_balance)."""
    return (await _profile_values(conn, user_id))[0]


async def get_points(conn: BaseDBAsyncClient | None, user_id: int) -> PointsResponse:
    """잔액 + 최근 순 내역 50개 (GET /points/me, A-6)."""
    balance, _ = await _profile_values(conn, user_id)
    logs = (
        await PointLog.filter(user_id=user_id)
        .using_db(conn)
        .order_by("-created_at", "-id")
        .limit(HISTORY_LIMIT)
        .prefetch_related("user_item__flower_type")
    )
    return PointsResponse(
        point_balance=balance,
        logs=[
            PointLogRow(
                point_log_id=log.id,
                date=log.log_date,
                reason=log.reason,
                amount=log.amount,
                balance_after=log.balance_after,
                item_name=log.user_item.flower_type.name if log.user_item else None,
            )
            for log in logs
        ],
    )


def _in_season(flower: FlowerType, today: date) -> bool:
    if flower.available_from and today < flower.available_from:
        return False
    return not (flower.available_to and today > flower.available_to)


def _lock_reason(flower: FlowerType) -> str | None:
    """해금 조건 문장. 연속 기록(MED-018)이 생기기 전에는 조건이 있는 상품은 늘 잠겨 있습니다."""
    if flower.unlock_streak_days:
        return f"연속 기록 {flower.unlock_streak_days}일을 채우면 살 수 있어요"
    return None


async def _owned_ids(conn: BaseDBAsyncClient | None, user_id: int) -> set[int]:
    return set(await UserItem.filter(user_id=user_id).using_db(conn).values_list("flower_type_id", flat=True))


def _now(now: datetime | None) -> datetime:
    return now or datetime.now(tz=config.TIMEZONE)


async def list_shop_items(
    conn: BaseDBAsyncClient | None, user_id: int, *, now: datetime | None = None
) -> ShopItemsResponse:
    """상점 목록 (GET /shop/items, A-5). 포인세티아는 판매 전 11월부터 예고합니다. 기본 꽃 → 가격 → id 순."""
    today = await routine_today(conn, user_id, _now(now))
    balance, next_id = await _profile_values(conn, user_id)
    owned_ids = await _owned_ids(conn, user_id)
    flowers = await FlowerType.all().using_db(conn)
    flowers.sort(key=lambda f: (not f.is_default, f.price_points or 0, f.id))

    items: list[ShopItem] = []
    for flower in flowers:
        owned = flower.is_default or flower.id in owned_ids
        lock_reason = None if owned else _lock_reason(flower)
        if not owned and not _in_season(flower, today):
            if flower.code != "poinsettia" or today.month != 11 or flower.available_from != date(today.year, 12, 1):
                continue
            lock_reason = "12월 판매 예정"
        short = 0 if owned else max(0, (flower.price_points or 0) - balance)
        items.append(
            ShopItem(
                flower_type_id=flower.id,
                code=flower.code,
                name=flower.name,
                image_path=flower.image_path,
                price_points=flower.price_points,
                is_default=flower.is_default,
                owned=owned,
                purchasable=not owned and lock_reason is None and short == 0,
                points_short=short,
                lock_reason=lock_reason,
            )
        )
    return ShopItemsResponse(point_balance=balance, next_flower_type_id=next_id, items=items)


# ---- 바꾸기 (회원 행 잠금, 커밋은 부르는 API) ----
async def _lock_user(conn: BaseDBAsyncClient | None, user_id: int) -> None:
    await User.filter(id=user_id).using_db(conn).select_for_update().get()


async def purchase(
    conn: BaseDBAsyncClient | None, user_id: int, flower_type_id: int, *, now: datetime | None = None
) -> PurchaseResponse:
    """포인트로 상품을 삽니다 (POST /shop/items/{id}/purchase). 회원 행을 잠가 두 번 눌러도 한 번만 빠짐."""
    await _lock_user(conn, user_id)
    flower = await FlowerType.filter(id=flower_type_id).using_db(conn).first()
    if flower is None:
        raise ShopItemNotFoundError
    if flower.is_default or flower.id in await _owned_ids(conn, user_id):
        raise ItemAlreadyOwnedError
    today = await routine_today(conn, user_id, _now(now))
    if flower.price_points is None or not _in_season(flower, today) or _lock_reason(flower):
        raise ItemNotAvailableError
    if await get_point_balance(conn, user_id) < flower.price_points:
        raise PointsNotEnoughError

    item = await UserItem.create(user_id=user_id, flower_type_id=flower.id, using_db=conn)
    balance = await _add_points(
        conn, user_id, -flower.price_points, PointReason.SHOP_PURCHASE, today, user_item_id=item.id
    )
    return PurchaseResponse(user_item_id=item.id, flower_type_id=flower.id, point_balance=balance)


async def set_next_flower(conn: BaseDBAsyncClient | None, user_id: int, flower_type_id: int | None) -> int | None:
    """'다음에 키울 꽃'을 고릅니다 (PUT /gardens/me/next-flower). 기본 꽃은 None으로 저장. 저장한 값을 돌려줌."""
    await _lock_user(conn, user_id)
    next_id: int | None = None
    if flower_type_id is not None:
        flower = await FlowerType.filter(id=flower_type_id).using_db(conn).first()
        if flower is None or flower.size_cells > 1:
            raise NextFlowerNotOwnedError
        if not flower.is_default:
            if flower.id not in await _owned_ids(conn, user_id):
                raise NextFlowerNotOwnedError
            next_id = flower.id
    profile = await get_or_create_profile(conn, user_id)
    profile.next_flower_type_id = next_id  # type: ignore[attr-defined]
    await profile.save(using_db=conn, update_fields=["next_flower_type_id", "updated_at"])
    return next_id


async def grant_demo_points(conn: BaseDBAsyncClient, user_id: int, now: datetime) -> None:
    """둘러보기 시작 포인트 500P와 demo_grant 내역 (명세 7-H, USER-014). 새 데모 회원을 만든 트랜잭션에서 부름."""
    today = await routine_today(conn, user_id, now)
    await _add_points(conn, user_id, DEMO_POINTS, PointReason.DEMO_GRANT, today)
