"""포인트 (REQ-MED-022, 명세 7-H).

- flower_bloomed()·flower_wilted(): judge_flower()가 꽃을 만들고 지울 때 부르는 꽃 포인트 규칙
- 잔액은 garden_profiles.point_balance, 내역은 point_logs. 둘 다 같은 트랜잭션에서 바꿉니다.

커밋하지 않습니다. 부르는 쪽이 회원 행을 잠근 트랜잭션 안에서 부릅니다(두 번 눌러도 한 번만).
"""

from datetime import date

from tortoise.backends.base.client import BaseDBAsyncClient

from app.models.enums import PointReason
from app.models.garden import DailyFlower, GardenProfile, PointLog

FLOWER_POINTS = 5  # 하루 꽃 완성 (REQ-MED-022)


async def get_or_create_profile(conn: BaseDBAsyncClient, user_id: int) -> GardenProfile:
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
    conn: BaseDBAsyncClient,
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
