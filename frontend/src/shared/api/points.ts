import { api } from "./client";
import { mockGetPoints, mockGetShopItems, mockPurchase, mockSetNextFlower } from "./mock";
import type { PointsResponse, PurchaseResponse, ShopItemsResponse } from "./types";
import { USE_MOCK } from "../config/env";

// ---- 7-H 포인트·꽃 상점 (2차, REQ-MED-022·023). 홈 헤더·상점(A-5)·내역(A-6)이 같이 씁니다 ----
export function getPoints(): Promise<PointsResponse> {
  if (USE_MOCK) return mockGetPoints();
  return api<PointsResponse>("/points/me");
}

export function getShopItems(): Promise<ShopItemsResponse> {
  if (USE_MOCK) return mockGetShopItems();
  return api<ShopItemsResponse>("/shop/items");
}

// 409 POINTS_NOT_ENOUGH·ITEM_ALREADY_OWNED·ITEM_NOT_AVAILABLE → 서버 message를 보여 주고 목록을 다시 불러옴
export function purchaseItem(flowerTypeId: number): Promise<PurchaseResponse> {
  if (USE_MOCK) return mockPurchase(flowerTypeId);
  return api<PurchaseResponse>(`/shop/items/${flowerTypeId}/purchase`, { method: "POST" });
}

// 기본 꽃으로 되돌리려면 null. 가지지 않은 꽃이면 422 (fields.flower_type_id)
export function setNextFlower(flowerTypeId: number | null): Promise<{ next_flower_type_id: number | null }> {
  if (USE_MOCK) return mockSetNextFlower(flowerTypeId);
  return api<{ next_flower_type_id: number | null }>("/gardens/me/next-flower", {
    method: "PUT",
    body: { flower_type_id: flowerTypeId },
  });
}
