// 환경 변수에서 읽는 앱 전역 설정. 여러 슬라이스에서 쓰므로 shared에 둡니다.
export const USE_MOCK = import.meta.env.VITE_USE_MOCK === "true";
// 2차 USER-014: true일 때만 로그인 화면에 [로그인 없이 둘러보기]를 보여 줍니다(백엔드 DEMO_ENABLED와 같이 켬)
export const DEMO_ENABLED = import.meta.env.VITE_DEMO_ENABLED === "true";
