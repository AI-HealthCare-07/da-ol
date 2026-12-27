import { api } from "./client";

// ---- 7-G POST·DELETE /push-subscriptions (2차, REQ-NOTI-002) ----
/** 브라우저 `PushSubscription.toJSON()`에서 뽑은 모양 */
export interface PushSubscriptionBody {
  endpoint: string;
  keys: { p256dh: string; auth: string };
}

export const savePushSubscription = (body: PushSubscriptionBody) =>
  api<{ push_subscription_id: number; created_at: string }>("/push-subscriptions", { method: "POST", body });

// 없거나 남의 구독이어도 204라서 호출하는 쪽이 있는지 확인할 필요가 없습니다
export const deletePushSubscription = (endpoint: string) =>
  api<void>(`/push-subscriptions?endpoint=${encodeURIComponent(endpoint)}`, { method: "DELETE" });
