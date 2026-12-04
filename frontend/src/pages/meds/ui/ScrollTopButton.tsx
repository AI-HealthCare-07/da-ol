import { useEffect, useState } from "react";

// 맨 위로 버튼 (C-2 약 상세). 약 정보 원문이 길어서 한 번에 위로 올라가게 합니다.
// 지금은 약 상세에서만 써서 이 화면 폴더에 둡니다. 다른 화면에서도 쓰게 되면 shared/ui로 꺼내요(FSD 규칙).

const SHOW_AFTER = 400; // 이만큼(px) 내려가야 버튼이 보임. 처음 화면에서는 필요 없어서 숨김

export default function ScrollTopButton() {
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
        // [상담] 버튼(bottom-6, h-14) 바로 위에 같은 오른쪽 줄로 둠
        <button
            type="button"
            onClick={() => window.scrollTo({ top: 0, behavior: "smooth" })}
            className="tap fixed right-[max(16px,calc(50%-224px))] bottom-24 flex h-14 w-14 flex-col items-center justify-center rounded-full border border-line bg-white text-[13px] font-bold text-ink shadow-lg"
            aria-label="맨 위로"
        >
            <span aria-hidden className="text-lg leading-none">↑</span>
            맨 위로
        </button>
    );
}
