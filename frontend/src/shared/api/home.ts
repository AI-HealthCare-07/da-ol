import { api } from "@/shared/api/client";
import { mockGetHome } from "@/shared/api/mock";
import type { HomeResponse } from "@/shared/api/types";
import { USE_MOCK } from "@/shared/config/env";

export function getHome(date?: string): Promise<HomeResponse> {
  if (USE_MOCK) return mockGetHome(date);
  return api<HomeResponse>(`/home${date ? `?date=${date}` : ""}`);
}
