// 내 화단 (A-3). 화단 화면(설아, REQ-MED-019)은 GardenPage, 날짜 칸은 GardenDayCell입니다.
// 화단 앨범(채민, REQ-MED-020): 위쪽 GardenMonthNav로 달을 넘깁니다. 지난 화단은 꽃 배치를 바꿀 수 없어 꾸미기 버튼을 숨깁니다(isPastMonth).
// 고칠 수 있는 지난주 칸은 지난달 화단에서도 누를 수 있습니다.
// 날짜 칸(설아, REQ-MED-019): 달력의 칸마다 GardenDayCell로 감싸면 아직 고칠 수 있는 지난주 칸이 그날 약통(홈)으로 이동합니다.
export { default as AdherenceSummary } from "./ui/AdherenceSummary";
export { default as GardenDayCell } from "./ui/GardenDayCell";
export { default as GardenMonthNav } from "./ui/GardenMonthNav";
export { default as GardenPage } from "./ui/GardenPage";
export { getGarden, isPastMonth } from "./api/garden";
export type { Adherence, AdherenceWindow, DayState, GardenDay, GardenResponse } from "./api/garden";
