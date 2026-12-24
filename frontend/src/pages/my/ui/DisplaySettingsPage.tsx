import { useLayoutEffect, useRef, useSyncExternalStore } from "react";
import { getTextSizeSnapshot, setLargeText, subscribeTextSize } from "@/shared/lib/textSize";
import "./DisplaySettingsPage.css";

// E-4 화면 설정 (2차, REQ-NFR-009). 글자 크게 보기를 켜고 끕니다.
// 이 기기에만 저장합니다(서버 저장 없음). 다른 기기에서는 따로 켜야 합니다.

export default function DisplaySettingsPage() {
  const { large, saveFailed } = useSyncExternalStore(subscribeTextSize, getTextSizeSnapshot);
  const warning = useRef<HTMLParagraphElement>(null);

  useLayoutEffect(() => {
    if (saveFailed) warning.current?.scrollIntoView({ block: "nearest" });
  }, [saveFailed, large]);

  const toggle = () => {
    setLargeText(!large);
  };

  return (
    <div className="display-settings flex flex-col gap-6 px-4 pt-2 pb-6">
      <section className="rounded-3xl bg-white p-4 shadow-card">
        <button
          type="button"
          role="switch"
          aria-checked={large}
          aria-describedby="text-size-description"
          onClick={toggle}
          className="tap flex w-full items-center justify-between gap-4 text-left text-lg font-bold"
        >
          <span>글자 크게 보기</span>
          <span
            aria-hidden
            className={`relative h-7 w-12 shrink-0 rounded-full transition-colors motion-reduce:transition-none ${large ? "bg-olive" : "bg-ink-sub/75"}`}
          >
            <span
              className={`absolute top-1 left-1 h-5 w-5 rounded-full bg-white transition-transform motion-reduce:transition-none ${large ? "translate-x-5" : ""}`}
            />
          </span>
        </button>
        {saveFailed ? (
          <p id="text-size-description" ref={warning} role="alert" className="mt-2 scroll-mt-32 scroll-mb-[calc(var(--tabs-height,0px)+0.5rem)] rounded-xl bg-whitegold-light px-3 py-2 text-pretty break-keep text-sun-ink">
            저장하지 못해 이 탭에만 적용했어요. 다시 열면 글자 크기가 달라질 수 있어요.
          </p>
        ) : (
          <p id="text-size-description" className="@container mt-2 leading-7 break-keep text-ink-sub">
            모든 화면의 글자가 커져요. <span className="whitespace-nowrap @max-[400px]:block">이 기기에만 적용돼요.</span>
          </p>
        )}
      </section>

      <section className="display-preview rounded-2xl bg-leaf-soft p-4" aria-label="미리 보기">
        <p className="text-base text-ink-sub">미리 보기</p>
        <p className="mt-2 text-lg font-bold break-keep">아침 식후 <time dateTime="08:30" className="whitespace-nowrap">08:30</time></p>
        <p className="mt-2 text-balance break-keep">식사 후 30분 안에 물과 함께 드세요.</p>
      </section>
    </div>
  );
}
