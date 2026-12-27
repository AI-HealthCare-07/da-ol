import { Link } from "react-router";
import type { DayState, GardenDay } from "../api/garden";
import DayPlant from "./DayPlant";
import GardenFence from "./GardenFence";

// 화단 날짜 칸 (REQ-MED-019, A-3). 아직 고칠 수 있는 지난주 날짜는 그날 약통(홈)으로 가는 링크, 그 밖은 누를 수 없는 칸입니다.
// 화면 읽기 프로그램에는 그림·숫자 대신 "11월 17일 화요일, 꽃이 핀 날, 복약 기록 수정"처럼 읽힙니다.
const STATE_LABEL: Record<DayState, string> = {
  flower: "꽃이 핀 날",
  soil: "다 못 먹은 날, 흙만 담긴 화분",
  empty: "빈 칸",
};
const WEEKDAYS = ["일", "월", "화", "수", "목", "금", "토"];

export type TodayStatus = "진행 중" | "복약 예정 없음" | "홈에서 확인";

interface Props {
  path: string | null;
  joinLeft: boolean;
  joinRight: boolean;
  todayStatus?: TodayStatus;
  day: GardenDay;
  emptyMonth: boolean;
  today: string; // 화단 응답의 today
}

export default function GardenDayCell({ day, today, emptyMonth, todayStatus, path, joinLeft, joinRight }: Props) {
  const [year, month, date] = day.date.split("-").map(Number);
  const weekday = WEEKDAYS[new Date(Date.UTC(year, month - 1, date)).getUTCDay()];
  const isToday = day.date === today;
  const isFuture = day.date > today;
  const status = isFuture ? "아직 오지 않은 날"
    : day.state !== "empty" ? STATE_LABEL[day.state]
    : isToday ? todayStatus ?? "확인 중" : "복약 예정 없음";
  const label = `${month}월 ${date}일 ${weekday}요일${isToday ? " 오늘" : ""}, ${status}`;
  // 7칸이 한 줄이라 높이만 48px, 너비는 칸에 맞춤 (docs/fe-code-convention.md 5장 예외)
  const cell = "min-h-12 flex flex-col items-center rounded-xl justify-center";
  const content = (
    <>
      <span
        aria-current={isToday ? "date" : undefined}
        className={`grid size-7 place-items-center leading-none tabular-nums ${
          isToday ? "rounded-full bg-sun/40 font-black text-ink"
            : path ? "font-bold text-olive-ink"
            : isFuture ? "font-normal text-[#757575]"
            : "font-semibold text-ink"
        }`}
      >
        <span className="relative [text-box:trim-both_cap_alphabetic]">
          {date}
          {path && <span aria-hidden="true" className="absolute -bottom-1 left-1/2 h-0.5 w-4 -translate-x-1/2 rounded-full bg-current" />}
        </span>
      </span>
      {!emptyMonth && status === "복약 예정 없음" ? (
        <GardenFence />
      ) : status === "진행 중" ? (
        <span aria-hidden="true" className="grid h-11 short-screen:h-8 place-items-center text-center">
          <span className="text-sm leading-tight font-bold break-keep text-olive-ink">진행 중</span>
        </span>
      ) : (
        <DayPlant state={day.state} flowerCode={day.flower_code} className="h-11 w-11 max-w-full short-screen:size-8" />
      )}
    </>
  );

  if (path === null) {
    return (
      <div role="img" aria-label={label} className={cell}>
        {content}
      </div>
    );
  }
  return (
    <Link
      to={path}
      aria-label={`${label}, 복약 기록 수정`}
      className={`${cell} relative isolate before:absolute before:-inset-y-0.5 before:-z-10 before:bg-leaf-soft
        ${joinLeft ? "before:left-0" : "before:left-0.5 before:rounded-l-[10px]"}
        ${joinRight ? "before:right-0" : "before:right-0.5 before:rounded-r-[10px]"}
        hover:before:bg-olive-soft active:before:bg-olive-line`}
    >
      {content}
    </Link>
  );
}
