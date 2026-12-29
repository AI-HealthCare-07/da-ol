import { createBrowserRouter } from "react-router";
import { AdminLogsPage } from "@/pages/admin-logs";
import { ChatPage } from "@/pages/chat";
import { GuestOnly, RequireAuth, RequireIncompleteProfile, RequireLogin } from "@/app/guards";
import AppLayout from "@/app/layouts/AppLayout";
import ListDetail from "@/app/layouts/ListDetail";
import GardenLayout from "./layouts/GardenLayout";
import { GuideListPage, GuidePage } from "@/pages/guide";
import { HealthProfilePage } from "@/pages/health-profile";
import { HomePage } from "@/pages/home";
import { KakaoCallbackPage, LoginPage } from "@/pages/login";
import { PartnerHomePage, PartnerInvitePage } from "@/pages/partner";
import { PointsPage } from "@/pages/points";
import { ProfileSetupPage } from "@/pages/profile-setup";
import { ManualEntryPage } from "@/pages/register-manual";
import { MedItemPage, MedsPage } from "@/pages/meds";
import { DisplaySettingsPage, MyPage, NotificationSettingsPage } from "@/pages/my";
import { ScanPage, ScanUploadPage } from "@/pages/scan";
import { ShopPage } from "@/pages/shop";
import { StatsPage } from "@/pages/stats";
import Placeholder from "@/shared/ui/Placeholder";

// 화면 번호는 와이어프레임(docs/planning/daol_wireframe.md) 기준
export const router = createBrowserRouter([
  {
    element: <GuestOnly />,
    children: [{ path: "/login", element: <LoginPage /> }], // A-1-1
  },
  { path: "/auth/kakao/callback", element: <KakaoCallbackPage /> },
  // 파트너 초대 화면: 로그인 전에도 열림. 로그인·간단 동의·수락을 이 화면에서 함 (2차, REQ-NOTI-006)
  { path: "/partner/invite/:token", element: <PartnerInvitePage /> },
  {
    element: <RequireLogin />,
    children: [{ path: "/partner", element: <PartnerHomePage /> }], // 파트너 화면: 추가 정보 입력 전 파트너도 들어옴. 카톡 알림 버튼이 여는 곳
  },
  {
    element: <RequireIncompleteProfile />,
    children: [{ path: "/signup/profile", element: <ProfileSetupPage /> }], // A-1-2
  },
  {
    element: <RequireAuth />,
    children: [
      {
        element: <AppLayout />, // 헤더 + 하단 탭 + 챗봇 버튼
        children: [
          { path: "/", element: <HomePage />, handle: { tab: "home", wide: true } }, // A-2 (데스크톱은 약통·약 목록 두 칸)
          { path: "/garden", element: <GardenLayout />, handle: { tab: "home", wide: true } }, // A-3 (2차). 홈에서 옆으로 넘기거나 `‹ 내 화단`으로 들어옴
          { path: "/meds", element: <ListDetail list={<MedsPage />} />, handle: { tab: "meds", title: "내 약" } },  // C-1
          { path: "/guides", element: <ListDetail list={<GuideListPage />} />, handle: { tab: "guides", title: "가이드" } }, // D-1
          { path: "/my", element: <MyPage />, handle: { tab: "my", title: "마이페이지", wide: true } }, // E-1
        ],
      },
      {
        element: <AppLayout sub />, // 하위 화면: 뒤로가기 + 제목, 모바일 하단 탭 유지
        children: [
          { path: "/register", element: <ScanUploadPage />, handle: { title: "처방 등록", hideDesktopHeader: true, hideChat: true, wide: true } }, // B-1-1
          { path: "/register/manual", element: <ManualEntryPage />, handle: { title: "직접 입력", hideChat: true, wide: true } }, // B-1-3
          { path: "/scans/:scanId", element: <ScanPage />, handle: { title: "인식 결과 확인", hideChat: true, wide: true } }, // B-1-2 읽는 중·실패, B-2
          { path: "/meds/prescriptions/:prescriptionId", element: <Placeholder code="C-1" title="처방 상세" />, handle: { title: "처방 상세" } },
          { path: "/meds/items/:itemId", element: <ListDetail list={<MedsPage />} detail={<MedItemPage />} />, handle: { title: "약 상세", paneTitle: "약 상세", wide: true } },  // C-2
          // C-1 [가이드 보기] → D-2. 데스크톱은 왼쪽 내 약 목록 + 오른쪽 가이드 (세로 탭은 `내 약`에 표시)
          {
            path: "/meds/guides/:prescriptionId",
            element: <ListDetail list={<MedsPage />} detail={<GuidePage />} />,
            handle: { title: "가이드", paneTitle: "가이드", hideChat: true, wide: true },
          },
          { path: "/guides/:prescriptionId", element: <ListDetail list={<GuideListPage />} detail={<GuidePage />} />, handle: { title: "가이드", paneTitle: "가이드 상세", hideChat: true, wide: true } }, // D-2. 데스크톱은 왼쪽 가이드 목록 + 오른쪽 가이드 (화면 안에 [챗봇에게 더 물어보기]가 있어 떠 있는 버튼은 숨김)
          { path: "/my/health", element: <HealthProfilePage />, handle: { title: "건강 프로필", hideChat: true, wide: true } }, // E-2
          { path: "/my/notifications", element: <NotificationSettingsPage />, handle: { title: "알림 설정", hideChat: true } }, // E-3 (2차, REQ-NOTI-002)
          { path: "/my/display", element: <DisplaySettingsPage />, handle: { title: "화면 설정", hideChat: true } }, // E-4 (2차, REQ-NFR-009)
          { path: "/chat", element: <ChatPage />, handle: { tab: "chat", title: "AI 건강 상담", hideChat: true, wide: true } }, // F-1
          { path: "/stats", element: <StatsPage />, handle: { title: "복약 통계", wide: true } }, // A-4 (3차). 내 화단 `통계` 버튼으로 들어옴
          { path: "/shop", element: <ShopPage />, handle: { tab: "shop", title: "꽃 상점", hideChat: true, wide: true } }, // A-5 (2차, REQ-MED-023). 홈·내 화단 포인트, 데스크톱 세로 탭
          { path: "/points", element: <PointsPage />, handle: { title: "포인트 내역", hideChat: true, wide: true } }, // A-6 (2차, REQ-MED-022). 꽃 상점의 `포인트 내역`
          { path: "/admin/logs", element: <AdminLogsPage />, handle: { title: "서버 로그", hideChat: true, wide: true } }, // 관리자 로그 (REQ-NFR-010 확장, 일반 메뉴 링크 없음)
        ],
      },
    ],
  },
  { path: "*", element: <Placeholder code="404" title="페이지를 찾을 수 없어요" /> },
]);
