import { Fragment, type ReactNode } from "react";
import { useLocation } from "react-router";
import { DESKTOP_QUERY, useMediaQuery } from "@/shared/lib/useMediaQuery";

// 목록 + 상세 두 칸 (데스크톱 C-1·D-1 → D-2, REQ-NFR-008).
// 데스크톱은 왼쪽에 목록(따로 스크롤), 오른쪽에 상세. 모바일은 상세만 전체 화면이고 목록은 그리지 않아 목록 API도 부르지 않습니다.
// 화면끼리는 서로 가져올 수 없어서(FSD) 두 화면을 묶는 일은 app 층에서 합니다.
export default function ListDetail({ list, detail }: { list: ReactNode; detail: ReactNode }) {
  const isDesktop = useMediaQuery(DESKTOP_QUERY);
  const { pathname } = useLocation();
  // 주소가 바뀌면(다른 처방) 상세를 새로 그려 이전 처방의 탭·내용이 남지 않게 함. 목록은 그대로 둠
  const detailPane = <Fragment key={pathname}>{detail}</Fragment>;

  if (!isDesktop) return detailPane;
  return (
    <div className="grid grid-cols-[minmax(0,2fr)_minmax(0,3fr)] items-start gap-2">
      <div className="sticky top-14 max-h-[calc(100vh-3.5rem)] overflow-y-auto pb-6">{list}</div>
      <div>{detailPane}</div>
    </div>
  );
}
