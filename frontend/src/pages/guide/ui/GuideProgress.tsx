import { useEffect, useState } from "react";
import type { InProgress } from "../api/guide";
import grown from "../assets/grown.webp";
import watering from "../assets/watering.webp";
import SproutLoader from "./SproutLoader";

// D-2 진행 상태: 가이드 만드는 중 → 내용 확인 중. 검증이 끝나기 전에는 본문을 표시하지 않습니다 (명세 7-1 비고)

const STEPS: { status: InProgress["status"]; label: string; text: string }[] = [
  { status: "generating", label: "가이드 만드는 중", text: "가이드를 만들고 있어요" },
  { status: "verifying", label: "내용 확인 중", text: "내용을 확인하고 있어요" },
];

const MESSAGE_MS = 8000;

interface Props {
  medication?: boolean;
  status: InProgress["status"];
  /** 만드는 중일 때 8초마다 차례로 바꿔 보여 줄 문구. 마지막 문구에서 멈춥니다 */
  messages?: string[];
  /** 문구 아래 작은 안내 (걸리는 시간 등) */
  hint?: string;
}

export default function GuideProgress({ medication, status, messages, hint }: Props) {
  const current = STEPS.findIndex((s) => s.status === status);
  const activeColor = medication ? "text-[#76510c]" : "text-sun-ink";
  const count = status === "generating" ? (messages?.length ?? 0) : 0;
  const [index, setIndex] = useState(0);

  useEffect(() => {
    if (index >= count - 1) return;
    const timer = window.setTimeout(() => setIndex(index + 1), MESSAGE_MS);
    return () => window.clearTimeout(timer);
  }, [index, count]);

  const text = count > 0 && messages ? messages[Math.min(index, count - 1)] : STEPS[current].text;
  return (
    <section className={`rounded-2xl bg-white py-6 text-center shadow-sm ${medication ? "px-4" : "px-6"}`}>
      {medication ? (
        <picture>
          <source media="(prefers-reduced-motion: no-preference)" srcSet={watering} />
          <img src={grown} alt="" width={256} height={140} className="mx-auto mb-6 drop-shadow-[0_5px_4px_#786b5b1c]" />
        </picture>
      ) : (
        <SproutLoader className="mx-auto h-36 w-36" />
      )}
      <p className={`mt-2 font-bold ${medication ? "text-xl break-keep" : "text-lg"}`} aria-live="polite">
        {text}…
      </p>
      {hint && <p className="mt-2 whitespace-pre-line text-ink-sub">{hint}</p>}
      <ol className={`mt-6 flex items-center justify-center gap-2 ${medication ? "text-base" : "text-[14px]"}`}>
        {STEPS.map((s, i) => (
          <li key={s.status} className="flex items-center gap-2">
            {i > 0 && <span aria-hidden className="text-ink-sub">→</span>}
            <span
              aria-current={i === current ? "step" : undefined}
              className={`rounded-full ${medication ? "px-2 leading-9" : "px-4 leading-7"} ${
                i === current ? `bg-whitegold-light font-bold ${activeColor}` : i < current ? "bg-leaf-soft text-leaf" : "text-ink-sub"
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
