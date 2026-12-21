import { useState } from "react";
import { isLargeText, setLargeText } from "@/shared/lib/textSize";

// E-4 화면 설정 (2차, REQ-NFR-009). 글자 크게 보기를 켜고 끕니다.
// 이 기기에만 저장합니다(서버 저장 없음). 다른 기기에서는 따로 켜야 합니다.

export default function DisplaySettingsPage() {
  const [large, setLarge] = useState(isLargeText);

  const toggle = () => {
    setLargeText(!large);
    setLarge(!large);
  };

  return (
    <div className="space-y-4 px-5 pt-2 pb-10">
      <section className="rounded-2xl bg-white p-5 shadow-sm">
        <button
          type="button"
          role="switch"
          aria-checked={large}
          onClick={toggle}
          className="tap flex w-full items-center justify-between gap-4 text-left text-lg font-bold"
        >
          <span>글자 크게 보기</span>
          <span
            aria-hidden
            className={`relative h-7 w-12 shrink-0 rounded-full transition-colors ${large ? "bg-leaf" : "bg-[#cfd8c8]"}`}
          >
            <span
              className={`absolute top-1 h-5 w-5 rounded-full bg-white transition-all ${large ? "left-6" : "left-1"}`}
            />
          </span>
        </button>
        <p className="mt-2 text-ink-sub">모든 화면의 글자가 커져요. 이 기기에만 적용돼요.</p>
      </section>

      <section className="rounded-2xl bg-leaf-soft p-5" aria-label="미리 보기">
        <p className="text-[15px] text-ink-sub">미리 보기</p>
        <p className="mt-1 text-lg font-bold">아침 식후 08:30</p>
        <p className="mt-1">식사 후 30분 안에 물과 함께 드세요.</p>
      </section>
    </div>
  );
}
