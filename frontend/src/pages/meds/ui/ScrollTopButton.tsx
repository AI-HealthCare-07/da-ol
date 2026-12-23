import { useEffect, useState } from "react";

// 맨 위로 버튼 (C-2 약 상세). 약 정보 원문이 길어서 한 번에 위로 올라가게 합니다.
// 지금은 약 상세에서만 써서 이 화면 폴더에 둡니다. 다른 화면에서도 쓰게 되면 shared/ui로 꺼내요(FSD 규칙).

const SHOW_AFTER = 400; // 이만큼(px) 내려가야 버튼이 보임. 처음 화면에서는 필요 없어서 숨김

export default function ScrollTopButton({ onClick }: { onClick: () => void }) {
  const [visible, setVisible] = useState(false);

  useEffect(() => {
    // 스크롤할 때마다 지금 위치를 보고 보일지 정함. passive: 스크롤을 막지 않는다고 브라우저에 알려 부드럽게
    const onScroll = () => setVisible(window.scrollY > SHOW_AFTER);
    onScroll(); // 새로고침으로 중간 위치에서 시작했을 때도 맞게
    window.addEventListener("scroll", onScroll, { passive: true });
    return () => window.removeEventListener("scroll", onScroll); // 화면을 떠나면 듣기 그만
  }, []);

  if (!visible) return null;
  return (
    <button
      type="button"
      onClick={onClick}
      className="tap app-fab top-1 z-20 flex h-12 items-center gap-1 rounded-xl px-1 text-base font-bold text-olive-ink hover:bg-leaf-soft"
    >
      <svg aria-hidden="true" viewBox="0 0 20 20" className="size-5" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
        <path d="M10 17V4M4 10l6-6 6 6" />
      </svg>
      맨 위로
    </button>
  );
}
