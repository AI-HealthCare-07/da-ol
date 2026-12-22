"""포인트 내역·꽃 상점·다음에 키울 꽃 API 테스트 (명세 7-H, REQ-MED-022·023)."""

from datetime import date, datetime
from typing import Any

from httpx import ASGITransport, AsyncClient, Response
from starlette import status
from tortoise.contrib.test import TestCase

from app.core import config
from app.core.jwt.tokens import AccessToken
from app.main import app
from app.models.enums import PointReason
from app.models.garden import FlowerType, GardenProfile, PointLog, UserItem
from app.models.users import User
from app.services import point_service
from app.tests.clock import default_routine_today

KST = config.TIMEZONE


class PointsShopTest(TestCase):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.user = await User.create(kakao_id="kakao-shop", nickname="정원사", is_profile_completed=True)
        self.other = await User.create(kakao_id="kakao-shop-other", nickname="이웃", is_profile_completed=True)
        self.daisy = await FlowerType.create(
            code="daisy", name="데이지", image_path="/flowers/daisy.svg", is_default=True
        )
        self.sunflower = await FlowerType.create(
            code="sunflower", name="해바라기", image_path="/flowers/sunflower.svg", price_points=200
        )
        self.tulip = await FlowerType.create(
            code="tulip", name="튤립", image_path="/flowers/tulip.svg", price_points=100
        )
        self.poinsettia = await FlowerType.create(
            code="poinsettia",
            name="포인세티아",
            image_path="/flowers/poinsettia.svg",
            price_points=200,
            available_from=date(2026, 12, 1),
            available_to=date(2026, 12, 31),
        )
        self.bonsai = await FlowerType.create(
            code="pine_bonsai",
            name="소나무 분재",
            image_path="/flowers/pine_bonsai.svg",
            price_points=1000,
            unlock_streak_days=7,
            size_cells=10,
        )

    async def give(self, points: int, user: User | None = None) -> None:
        await GardenProfile.create(user_id=(user or self.user).id, point_balance=points)

    async def call(self, method: str, path: str, *, user: User | None = None, json: Any = None) -> Response:
        token = AccessToken.for_user(user or self.user)
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            return await client.request(
                method, f"/api/v1{path}", json=json, headers={"Authorization": f"Bearer {token}"}
            )

    async def balance(self) -> int:
        return (await GardenProfile.get(user_id=self.user.id)).point_balance

    # ---- GET /points/me ----
    async def test_points_without_profile_is_zero(self) -> None:
        response = await self.call("GET", "/points/me")

        assert response.status_code == status.HTTP_200_OK
        assert response.json() == {"point_balance": 0, "logs": []}
        assert not await GardenProfile.filter(user_id=self.user.id).exists()  # 조회는 행을 만들지 않음

    async def test_points_history_newest_first_mine_only(self) -> None:
        await self.give(310)
        await PointLog.create(
            user_id=self.user.id, reason=PointReason.FLOWER_COMPLETE, amount=5, balance_after=310,
            log_date=date(2026, 12, 20),
        )  # fmt: skip
        item = await UserItem.create(user_id=self.user.id, flower_type_id=self.tulip.id)
        await PointLog.create(
            user_id=self.user.id, reason=PointReason.SHOP_PURCHASE, amount=-100, balance_after=210,
            log_date=date(2026, 12, 21), user_item_id=item.id,
        )  # fmt: skip
        await PointLog.create(
            user_id=self.other.id, reason=PointReason.FLOWER_COMPLETE, amount=5, balance_after=5,
            log_date=date(2026, 12, 21),
        )  # fmt: skip

        body = (await self.call("GET", "/points/me")).json()

        assert body["point_balance"] == 310
        assert [
            (log["date"], log["reason"], log["amount"], log["balance_after"], log["item_name"]) for log in body["logs"]
        ] == [
            ("2026-12-21", "shop_purchase", -100, 210, "튤립"),
            ("2026-12-20", "flower_complete", 5, 310, None),
        ]
        assert set(body["logs"][0]) == {"point_log_id", "date", "reason", "amount", "balance_after", "item_name"}

    # ---- GET /shop/items ----
    async def test_shop_items_order_and_flags(self) -> None:
        await self.give(150)

        body = await point_service.list_shop_items(None, self.user.id, now=datetime(2026, 12, 21, 12, tzinfo=KST))

        assert body.point_balance == 150
        assert body.next_flower_type_id is None
        rows = {i.code: i for i in body.items}
        assert [i.code for i in body.items] == ["daisy", "tulip", "sunflower", "poinsettia", "pine_bonsai"]
        assert (rows["daisy"].owned, rows["daisy"].purchasable, rows["daisy"].points_short) == (True, False, 0)
        assert (rows["tulip"].owned, rows["tulip"].purchasable, rows["tulip"].points_short) == (False, True, 0)
        assert (rows["sunflower"].purchasable, rows["sunflower"].points_short) == (False, 50)
        assert rows["pine_bonsai"].lock_reason == "연속 기록 7일을 채우면 살 수 있어요"
        assert rows["pine_bonsai"].purchasable is False
        assert rows["tulip"].lock_reason is None

    async def test_poinsettia_preview_before_december(self) -> None:
        await self.give(500)
        for month, day in [(10, 31), (11, 1), (11, 30), (12, 1), (12, 31)]:
            now = datetime(2026, month, day, 12, tzinfo=KST)
            shop = await point_service.list_shop_items(None, self.user.id, now=now)
            rows = {item.code: item for item in shop.items}
            if month == 10:
                assert "poinsettia" not in rows
                continue
            item = rows["poinsettia"]
            assert item.purchasable == (month == 12)
            assert item.lock_reason == ("12월 판매 예정" if month == 11 else None)
            if month == 11:
                with self.assertRaises(point_service.ItemNotAvailableError):
                    await point_service.purchase(None, self.user.id, self.poinsettia.id, now=now)
                assert await self.balance() == 500

    async def test_seasonal_item_hidden_outside_window_unless_owned(self) -> None:
        january = datetime(2027, 1, 5, 12, tzinfo=KST)

        codes = [i.code for i in (await point_service.list_shop_items(None, self.user.id, now=january)).items]
        assert "poinsettia" not in codes

        await UserItem.create(user_id=self.user.id, flower_type_id=self.poinsettia.id)
        items = (await point_service.list_shop_items(None, self.user.id, now=january)).items
        owned = next(i for i in items if i.code == "poinsettia")
        assert owned.owned is True

    async def test_shop_items_api_shape(self) -> None:
        response = await self.call("GET", "/shop/items")

        assert response.status_code == status.HTTP_200_OK
        body = response.json()
        assert set(body) == {"point_balance", "next_flower_type_id", "items"}
        assert set(body["items"][0]) == {
            "flower_type_id", "code", "name", "image_path", "price_points", "is_default", "owned", "purchasable",
            "points_short", "lock_reason",
        }  # fmt: skip

    # ---- POST /shop/items/{id}/purchase ----
    async def test_purchase_takes_points_and_records(self) -> None:
        await self.give(150)

        response = await self.call("POST", f"/shop/items/{self.tulip.id}/purchase")

        assert response.status_code == status.HTTP_201_CREATED
        item = await UserItem.get(user_id=self.user.id, flower_type_id=self.tulip.id)
        assert response.json() == {"user_item_id": item.id, "flower_type_id": self.tulip.id, "point_balance": 50}
        assert await self.balance() == 50
        log = await PointLog.get(user_id=self.user.id)
        assert (log.reason, log.amount, log.balance_after, log.user_item_id, log.log_date) == (  # type: ignore[attr-defined]
            PointReason.SHOP_PURCHASE, -100, 50, item.id, default_routine_today(),
        )  # fmt: skip

    async def test_purchase_not_enough_points(self) -> None:
        await self.give(150)

        response = await self.call("POST", f"/shop/items/{self.sunflower.id}/purchase")

        assert response.status_code == status.HTTP_409_CONFLICT
        assert response.json()["code"] == "POINTS_NOT_ENOUGH"
        assert response.json()["message"] == "포인트가 모자라요"
        assert await self.balance() == 150
        assert not await UserItem.filter(user_id=self.user.id).exists()
        assert not await PointLog.filter(user_id=self.user.id).exists()

    async def test_purchase_without_profile_is_not_enough(self) -> None:
        response = await self.call("POST", f"/shop/items/{self.tulip.id}/purchase")

        assert response.json()["code"] == "POINTS_NOT_ENOUGH"

    async def test_purchase_owned_or_default_is_conflict(self) -> None:
        await self.give(500)
        assert (await self.call("POST", f"/shop/items/{self.tulip.id}/purchase")).status_code == 201

        again = await self.call("POST", f"/shop/items/{self.tulip.id}/purchase")
        default = await self.call("POST", f"/shop/items/{self.daisy.id}/purchase")

        assert (again.status_code, again.json()["code"]) == (409, "ITEM_ALREADY_OWNED")
        assert (default.status_code, default.json()["code"]) == (409, "ITEM_ALREADY_OWNED")
        assert await self.balance() == 400

    async def test_purchase_locked_item_not_available(self) -> None:
        await self.give(2000)

        response = await self.call("POST", f"/shop/items/{self.bonsai.id}/purchase")

        assert (response.status_code, response.json()["code"]) == (409, "ITEM_NOT_AVAILABLE")
        assert response.json()["message"] == "지금은 살 수 없는 상품이에요"
        assert await self.balance() == 2000

    async def test_purchase_out_of_season_not_available(self) -> None:
        await self.give(500)

        with self.assertRaises(point_service.ItemNotAvailableError):
            await point_service.purchase(
                None, self.user.id, self.poinsettia.id, now=datetime(2027, 1, 5, 12, tzinfo=KST)
            )

    async def test_purchase_unknown_item_404(self) -> None:
        await self.give(500)

        response = await self.call("POST", "/shop/items/999999/purchase")

        assert (response.status_code, response.json()["code"]) == (404, "NOT_FOUND")

    # ---- PUT /gardens/me/next-flower ----
    async def test_next_flower_owned_item(self) -> None:
        await UserItem.create(user_id=self.user.id, flower_type_id=self.tulip.id)

        response = await self.call("PUT", "/gardens/me/next-flower", json={"flower_type_id": self.tulip.id})

        assert response.status_code == status.HTTP_200_OK
        assert response.json() == {"next_flower_type_id": self.tulip.id}
        profile = await GardenProfile.get(user_id=self.user.id)
        assert profile.next_flower_type_id == self.tulip.id  # type: ignore[attr-defined]

    async def test_next_flower_back_to_default(self) -> None:
        await UserItem.create(user_id=self.user.id, flower_type_id=self.tulip.id)
        await GardenProfile.create(user_id=self.user.id, next_flower_type_id=self.tulip.id)

        by_id = await self.call("PUT", "/gardens/me/next-flower", json={"flower_type_id": self.daisy.id})
        assert by_id.json() == {"next_flower_type_id": None}
        by_null = await self.call("PUT", "/gardens/me/next-flower", json={"flower_type_id": None})
        assert by_null.json() == {"next_flower_type_id": None}
        assert (await GardenProfile.get(user_id=self.user.id)).next_flower_type_id is None  # type: ignore[attr-defined]

    async def test_next_flower_not_owned_or_decoration_is_422(self) -> None:
        await UserItem.create(user_id=self.other.id, flower_type_id=self.tulip.id)  # 남의 것
        await UserItem.create(user_id=self.user.id, flower_type_id=self.bonsai.id)  # 꾸미기 상품

        for flower_type_id in (self.tulip.id, self.bonsai.id, 999999):
            response = await self.call("PUT", "/gardens/me/next-flower", json={"flower_type_id": flower_type_id})
            assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT
            assert response.json()["fields"] == {"flower_type_id": "가진 꽃만 고를 수 있어요"}
        assert not await GardenProfile.filter(user_id=self.user.id).exists()
