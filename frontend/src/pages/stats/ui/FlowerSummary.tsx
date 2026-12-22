import { NO_RECORD } from "./label";

export default function FlowerSummary({ title, value }: { title: string; value: string }) {
  return (
    <section className="flex items-center justify-between gap-2 rounded-[26px] bg-olive-soft p-5 text-olive-ink">
      <div>
        <h2 className="font-bold">{title}</h2>
        <p className={value === NO_RECORD ? "mt-2 text-xl font-bold" : "mt-1 text-[42px] leading-tight font-extrabold tracking-tight"}>{value}</p>
      </div>
      <img src="/flowers/front/daisy.png" alt="" className="h-32 w-[30%] max-w-24 object-contain" />
    </section>
  );
}
