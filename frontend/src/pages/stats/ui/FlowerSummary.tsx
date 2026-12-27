import { FlowerFront, flowerFront } from "@/entities/flower";
import { NO_RECORD } from "./label";

export default function FlowerSummary({ title, value, flowerCode, hasFlowers }: { title: string; value: string; flowerCode: string; hasFlowers: boolean }) {
  const flower = flowerFront(flowerCode);
  return (
    <section className="flex items-center justify-between gap-2 rounded-[24px] bg-olive-soft p-4 text-olive-ink">
      <div>
        <h2 className="text-lg font-bold">{title}</h2>
        <p className={value === NO_RECORD ? "mt-2 text-xl font-bold" : "mt-2 text-[42px] leading-tight font-extrabold tabular-nums tracking-tight"}>{value}</p>
        {hasFlowers && flower && <p className="mt-2 break-keep text-base text-ink-sub">가장 많이 피운 꽃 · {flower.name}</p>}
      </div>
      <FlowerFront code={flowerCode} className="h-24 shrink-0 w-[30%] max-w-24 object-contain" />
    </section>
  );
}
