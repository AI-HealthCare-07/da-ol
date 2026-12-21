import { useEffect, useState } from "react";

import { getDailyRoutines } from "@/shared/api/dailyRoutines";
import { USE_MOCK } from "@/shared/config/env";

import { type BoundaryRoutines, routineTodayKST } from "./date";

/** 회원 일과 기준 '오늘'(서버 routine_today()와 같음). 일과를 받기 전·못 받으면 기본 일과(경계 03:00)로 계산합니다.
 *  가짜 모드에는 일과 응답이 없어 기본 일과를 씁니다. */
export function useRoutineToday(): string {
  const [routines, setRoutines] = useState<BoundaryRoutines | null>(null);

  useEffect(() => {
    if (USE_MOCK) return;
    let alive = true;
    getDailyRoutines()
      .then((r) => alive && setRoutines(r.routines))
      .catch(() => {}); // 못 받아도 기본 일과로 계산하고, 서버 검사가 최종 기준
    return () => {
      alive = false;
    };
  }, []);

  return routineTodayKST(routines);
}
