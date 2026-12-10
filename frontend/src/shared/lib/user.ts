import type { Me } from "@/shared/api/types";

/** 성별 표기 (A-1-2 확인 팝업, E-1 내 정보) */
export function genderLabel(g: NonNullable<Me["gender"]>): string {
  return g === "female" ? "여성" : "남성";
}
