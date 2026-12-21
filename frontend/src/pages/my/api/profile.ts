// E-1 내 정보 수정·회원탈퇴 API (REQ-USER-009·011, 명세 7-F GET /users/me/profile-image, PATCH·DELETE /users/me)
import { api, apiBlob } from "@/shared/api/client";
import type { Me } from "@/shared/api/types";

export interface UpdateMeParams {
  nickname?: string;
  profileImage?: File | null;
  removeProfileImage?: boolean;
}

// client.ts가 BASE(/api/v1)를 붙이므로 서버가 내려준 경로의 접두사를 뺍니다.
export function fetchProfileImage(url: string, signal?: AbortSignal): Promise<Blob> {
  const path = url.replace(/^\/api\/v1/, "");
  return apiBlob(path, { signal });
}

export function updateMe({ nickname, profileImage, removeProfileImage }: UpdateMeParams): Promise<Me> {
  const form = new FormData();
  if (nickname !== undefined) form.append("nickname", nickname);
  if (profileImage) form.append("profile_image", profileImage);
  if (removeProfileImage) form.append("remove_profile_image", "true");
  return api<Me>("/users/me", { method: "PATCH", body: form });
}

export function withdrawMe(): Promise<void> {
  return api<void>("/users/me", { method: "DELETE" });
}
