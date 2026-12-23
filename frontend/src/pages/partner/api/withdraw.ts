// 파트너 화면의 회원탈퇴 (REQ-USER-011, 명세 7-F DELETE /users/me). 추가 정보 입력 전 파트너도 부를 수 있음(1-1 예외, #356)
import { api } from "@/shared/api/client";
import { USE_MOCK } from "@/shared/config/env";

export function withdrawPartner(): Promise<void> {
  if (USE_MOCK) return Promise.resolve();
  return api<void>("/users/me", { method: "DELETE" });
}
