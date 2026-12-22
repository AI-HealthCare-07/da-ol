import { Link } from "react-router";
import { pillboxPath, type DayState, type GardenDay } from "../api/garden";
import DayPlant from "./DayPlant";

// 화단 날짜 칸 (REQ-MED-019, A-3). 아직 고칠 수 있는 지난주 날짜는 그날 약통(홈)으로 가는 링크, 그 밖은 누를 수 없는 칸입니다.
// 누를 수 있는 날을 묶는 상자는 화단 화면(GardenPage)이 칸 뒤에 그립니다.
// 화면 읽기 프로그램에는 그림·숫자 대신 "11월 17일 화요일, 꽃이 핀 날, 약통 보기"처럼 읽힙니다.
const STATE_LABEL: Record<DayState, string> = {
  flower: "꽃이 핀 날",
  soil: "다 못 먹은 날, 흙만 담긴 화분",
  empty: "빈 칸",
};
const WEEKDAYS = ["일", "월", "화", "수", "목", "금", "토"];

interface Props {
  day: GardenDay;
  today: string; // 화단 응답의 today
}

export default function GardenDayCell({ day, today }: Props) {
  const [year, month, date] = day.date.split("-").map(Number);
  const weekday = WEEKDAYS[new Date(Date.UTC(year, month - 1, date)).getUTCDay()];
  const isToday = day.date === today;
  const label = `${month}월 ${date}일 ${weekday}요일${isToday ? " 오늘" : ""}, ${STATE_LABEL[day.state]}`;
  const path = pillboxPath(day.date, today);
  // 7칸이 한 줄이라 높이만 48px, 너비는 칸에 맞춤 (docs/fe-code-convention.md 5장 예외)
  const cell = "min-h-12 flex flex-col items-center rounded-xl py-0.5";
  const content = (
    <>
      <span className={`min-w-7 rounded-full text-center ${isToday ? "bg-sun font-bold text-ink" : "text-ink-sub"}`}>{date}</span>
      <DayPlant state={day.state} flowerCode={day.flower_code} />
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
    <Link to={path} aria-label={`${label}, 약통 보기`} className={cell}>
      {content}
    </Link>
  );
}
