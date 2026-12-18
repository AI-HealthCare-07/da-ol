// E-1 내 정보 수정·회원탈퇴 API (REQ-USER-009·011, 명세 7-F GET /users/me/profile-image, PATCH·DELETE /users/me)
import { api, apiBlob } from "@/shared/api/client";
import type { Me } from "@/shared/api/types";

// shared/api/types.ts를 건드리지 않아 다른 PR과 충돌을 피합니다.
export type MyProfile = Me & {
  profile_image_url?: string | null;
};

export interface UpdateMeParams {
  nickname?: string;
  profileImage?: File | null;
  removeProfileImage?: boolean;
}

// client.ts가 BASE(/api/v1)를 붙이므로 서버가 내려준 경로의 접두사를 뗍니다.
export function fetchProfileImage(url: string, signal?: AbortSignal): Promise<Blob> {
  const path = url.replace(/^\/api\/v1/, "");
  return apiBlob(path, { signal });
}

export function updateMe({ nickname, profileImage, removeProfileImage }: UpdateMeParams): Promise<MyProfile> {
  const form = new FormData();
  if (nickname !== undefined) form.append("nickname", nickname);
  if (profileImage) form.append("profile_image", profileImage);
  if (removeProfileImage) form.append("remove_profile_image", "true");
  return api<MyProfile>("/users/me", { method: "PATCH", body: form });
}

export function withdrawMe(): Promise<void> {
  return api<void>("/users/me", { method: "DELETE" });
}
