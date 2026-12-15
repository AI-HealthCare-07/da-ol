import { api } from "@/shared/api/client";
import { mockGetHome, mockPatchIntake } from "@/shared/api/mock";
import type { HomeResponse, IntakePatchResponse } from "@/shared/api/types";
import { USE_MOCK } from "@/shared/config/env";

export function getHome(date?: string): Promise<HomeResponse> {
  if (USE_MOCK) return mockGetHome(date);
  return api<HomeResponse>(`/home${date ? `?date=${date}` : ""}`);
}

// 약 하나(복용 기록 한 줄) 체크·취소 (명세 4장 PATCH /intakes/{intake_id})
export function patchIntake(intakeId: number, status: "taken" | "pending"): Promise<IntakePatchResponse> {
  if (USE_MOCK) return mockPatchIntake(intakeId, status);
  return api<IntakePatchResponse>(`/intakes/${intakeId}`, { method: "PATCH", body: { status } });
}

export interface PatchInOrderResult {
  results: IntakePatchResponse[]; // 성공한 응답 (보낸 순서대로)
  error?: unknown; // 실패하면 그 자리에서 멈추고 에러를 담음. 앞에서 성공한 기록은 되돌리지 않음
}

// 칸 전체 체크: 동시에 보내면 꽃 판단이 어긋날 수 있어 하나씩 순서대로 보냅니다.
// 같은 상태를 다시 보내도 서버가 그대로 두므로, 실패 후 다시 눌러 남은 기록만 보내도 안전합니다.
export async function patchIntakesInOrder(intakeIds: number[], status: "taken" | "pending"): Promise<PatchInOrderResult> {
  const results: IntakePatchResponse[] = [];
  for (const id of intakeIds) {
    try {
      results.push(await patchIntake(id, status));
    } catch (error) {
      return { results, error };
    }
  }
  return { results };
}
