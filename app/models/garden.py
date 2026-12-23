from tortoise import fields, models
from tortoise.indexes import Index

from app.models.enums import PointReason


class FlowerType(models.Model):
    """[2차] 꽃 종류·상점 상품 (ERD flower_types, MED-023, 명세 7-H). 행은 마이그레이션에서 넣습니다."""

    id = fields.BigIntField(primary_key=True)
    code = fields.CharField(max_length=30, unique=True, description="daisy / tulip / poinsettia / pine_bonsai ...")
    name = fields.CharField(max_length=50)
    image_path = fields.CharField(max_length=500, description="꽃 SVG 경로 (프론트 public)")
    is_default = fields.BooleanField(default=False, description="기본 꽃 표시")
    price_points = fields.IntField(null=True, description="상점 가격. 기본 꽃은 NULL")
    available_from = fields.DateField(null=True, description="계절 한정 시작일")
    available_to = fields.DateField(null=True, description="계절 한정 종료일")
    unlock_streak_days = fields.IntField(null=True, description="해금 조건 (연속 기록 N일)")
    size_cells = fields.IntField(default=1, description="꾸미기 공간 칸 수 (소나무 분재 10칸)")

    class Meta:
        table = "flower_types"


class DailyFlower(models.Model):
    """하루 복용을 모두 체크하면 피는 꽃 (ERD v2 daily_flowers, MED-017·019).

    다 못 먹은 날은 행 없음 = 빈 흙.
    """

    id = fields.BigIntField(primary_key=True)
    user: fields.ForeignKeyRelation = fields.ForeignKeyField(
        "models.User", related_name="daily_flowers", on_delete=fields.CASCADE
    )
    log_date = fields.DateField(description="일과 기준 하루 (intake_logs.log_date 와 같은 기준)")
    flower_type: fields.ForeignKeyNullableRelation[FlowerType] = fields.ForeignKeyField(
        "models.FlowerType",
        related_name="daily_flowers",
        null=True,
        on_delete=fields.SET_NULL,
        description="[2차] 핀 꽃 종류 (MED-023). NULL = 기본 꽃",
    )
    is_rest_day = fields.BooleanField(default=False, description="[3차] 쉼표로 지킨 날")
    points_awarded = fields.IntField(default=0, description="[2차] 오늘 꽃 5P (MED-022). 지난 날짜 수정으로 피면 0")
    created_at = fields.DatetimeField(auto_now_add=True)

    class Meta:
        table = "daily_flowers"
        unique_together = (("user", "log_date"),)


class GardenProfile(models.Model):
    """[2차] 회원당 1행인 화단 값 (ERD garden_profiles). 포인트 잔액·다음에 키울 꽃(MED-022·023).

    회원 행을 잠근 상태에서 없으면 만듭니다. 연속 기록(MED-018)·쉼표(MED-024) 칸은 각 담당이 더합니다.
    """

    user: fields.OneToOneRelation = fields.OneToOneField(
        "models.User", related_name="garden_profile", on_delete=fields.CASCADE, primary_key=True
    )
    point_balance = fields.IntField(default=0, description="현재 포인트. 꽃이 지면 받은 만큼 빼므로 음수일 수 있음")
    next_flower_type: fields.ForeignKeyNullableRelation[FlowerType] = fields.ForeignKeyField(
        "models.FlowerType",
        related_name="next_of_profiles",
        null=True,
        on_delete=fields.SET_NULL,
        description="'다음에 키울 꽃'. NULL이면 기본 꽃",
    )
    updated_at = fields.DatetimeField(auto_now=True)
    longest_streak = fields.IntField(
        default=0,
        description="최장 연속 기록 (MED-018). 통계 화면(MED-021)은 3차",
    )

    class Meta:
        table = "garden_profiles"


class UserItem(models.Model):
    """[2차] 상점에서 산 씨앗·특별 상품 (ERD user_items, MED-023). 같은 상품은 한 번만."""

    id = fields.BigIntField(primary_key=True)
    user: fields.ForeignKeyRelation = fields.ForeignKeyField(
        "models.User", related_name="user_items", on_delete=fields.CASCADE
    )
    flower_type: fields.ForeignKeyRelation[FlowerType] = fields.ForeignKeyField(
        "models.FlowerType", related_name="user_items", on_delete=fields.RESTRICT
    )
    purchased_at = fields.DatetimeField(auto_now_add=True)
    placed_month = fields.CharField(max_length=7, null=True, description="특별 상품을 둔 화단 달. 꾸미기는 3차")
    slot_index = fields.IntField(null=True, description="꾸미기 공간 위치. 꾸미기는 3차")

    class Meta:
        table = "user_items"
        unique_together = (("user", "flower_type"),)


class PointLog(models.Model):
    """[2차] 포인트 적립·사용 내역 (ERD point_logs, MED-022, 명세 7-H). 현금성 교환 없음(NFR-018)."""

    id = fields.BigIntField(primary_key=True)
    user: fields.ForeignKeyRelation = fields.ForeignKeyField(
        "models.User", related_name="point_logs", on_delete=fields.CASCADE
    )
    reason = fields.CharEnumField(PointReason, max_length=20)
    amount = fields.IntField(description="+ 적립 / − 사용·취소")
    balance_after = fields.IntField(description="이 줄 뒤 잔액")
    log_date = fields.DateField(description="내역에 보일 날짜. 꽃은 그 꽃의 날, 구매·지급은 그때의 오늘")
    daily_flower: fields.ForeignKeyNullableRelation[DailyFlower] = fields.ForeignKeyField(
        "models.DailyFlower",
        related_name="point_logs",
        null=True,
        on_delete=fields.SET_NULL,
        description="꽃이 지워져도 내역은 남음",
    )
    user_item: fields.ForeignKeyNullableRelation[UserItem] = fields.ForeignKeyField(
        "models.UserItem", related_name="point_logs", null=True, on_delete=fields.SET_NULL
    )
    created_at = fields.DatetimeField(auto_now_add=True)

    class Meta:
        table = "point_logs"
        indexes = (Index(fields=("user_id", "created_at")),)
