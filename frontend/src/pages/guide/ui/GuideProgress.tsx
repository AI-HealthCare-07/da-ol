import { useEffect, useState } from "react";
import type { InProgress } from "../api/guide";
import grown from "../assets/grown.webp";
import watering from "../assets/watering.webp";

// D-2 진행 상태: 가이드 만드는 중 → 내용 확인 중. 검증이 끝나기 전에는 본문을 표시하지 않습니다 (명세 7-1 비고)

const STEPS: { status: InProgress["status"]; label: string; text: string }[] = [
  { status: "generating", label: "가이드 만드는 중", text: "가이드를 만들고 있어요" },
  { status: "verifying", label: "내용 확인 중", text: "내용을 확인하고 있어요" },
];

const MESSAGE_MS = 8000;

interface Props {
  status: InProgress["status"];
  /** 만드는 중일 때 8초마다 차례로 바꿔 보여 줄 문구. 마지막 문구에서 멈춥니다 */
  messages?: string[];
}

export default function GuideProgress({ status, messages }: Props) {
  const current = STEPS.findIndex((s) => s.status === status);
  const count = status === "generating" ? (messages?.length ?? 0) : 0;
  const [index, setIndex] = useState(0);

  useEffect(() => {
    if (index >= count - 1) return;
    const timer = window.setTimeout(() => setIndex(index + 1), MESSAGE_MS);
    return () => window.clearTimeout(timer);
  }, [index, count]);

  const text = count > 0 && messages ? messages[Math.min(index, count - 1)] : STEPS[current].text;
  return (
    <section className="rounded-3xl bg-white px-4 py-6 text-center shadow-card">
      <picture>
        <source media="(prefers-reduced-motion: no-preference)" srcSet={watering} />
        <img src={grown} alt="" width={256} height={140} className="mx-auto mb-6 drop-shadow-[0_5px_4px_#786b5b1c]" />
      </picture>
      <p className="mt-2 text-xl font-extrabold break-keep text-olive-ink" aria-live="polite">
        {text}…
      </p>
      <p className="mt-2 break-keep text-balance text-ink-sub">다른 화면을 봐도 계속 만들어요.</p>
      <ol className="@container mx-auto mt-6 flex max-w-[400px] items-center gap-1">
        {STEPS.map((s, i) => (
          <li key={s.status} className="flex flex-1 items-center gap-1 @min-[320px]:gap-2">
            {i > 0 && <span aria-hidden className="text-ink-sub">→</span>}
            <span
              aria-current={i === current ? "step" : undefined}
              className={`flex min-h-[50px] flex-1 items-center justify-center rounded-full px-1 py-2 text-base break-keep @min-[320px]:text-[17px] ${
                i === current ? "bg-whitegold-light font-bold text-sun-ink" : i < current ? "bg-leaf-soft text-olive" : "bg-cream text-ink-sub"
              }`}
            >
              {s.label}
            </span>
          </li>
        ))}
      </ol>
    </section>
  );
}
