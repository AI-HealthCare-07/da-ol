import { NO_RECORD } from "./label";

const flowers: Record<string, { image: string; name: string }> = {
  daisy: { image: "daisy", name: "데이지" },
  tulip: { image: "tulip", name: "튤립" },
  sunflower: { image: "sunflower", name: "해바라기" },
  poinsettia: { image: "poinsettia", name: "포인세티아" },
  pine_bonsai: { image: "bonsai", name: "소나무 분재" },
  orchid: { image: "orchid-bare", name: "난초" },
};

export default function FlowerSummary({ title, value, flowerCode, hasFlowers }: { title: string; value: string; flowerCode: string; hasFlowers: boolean }) {
  const flower = flowers[flowerCode] ?? flowers.daisy;
  return (
    <section className="flex items-center justify-between gap-2 rounded-[24px] bg-olive-soft p-4 text-olive-ink">
      <div>
        <h2 className="text-lg font-bold">{title}</h2>
        <p className={value === NO_RECORD ? "mt-2 text-xl font-bold" : "mt-2 text-[42px] leading-tight font-extrabold tabular-nums tracking-tight"}>{value}</p>
        {hasFlowers && <p className="mt-2 break-keep text-base text-ink-sub">가장 많이 피운 꽃 · {flower.name}</p>}
      </div>
      <img src={`/flowers/front/${flower.image}.png`} alt="" className="h-24 shrink-0 w-[30%] max-w-24 object-contain" />
    </section>
  );
}
