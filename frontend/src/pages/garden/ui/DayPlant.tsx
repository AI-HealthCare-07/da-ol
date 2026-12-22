import type { DayState } from "../api/garden";

export default function DayPlant({
  state,
  flowerCode = null,
  className = "h-9 w-8",
}: {
  state: DayState;
  flowerCode?: string | null;
  className?: string;
}) {
  if (state === "empty") return <span aria-hidden="true" className={className} />;

  const flower = flowerCode === "tulip" || flowerCode === "sunflower" || flowerCode === "poinsettia" ? flowerCode : "daisy";
  const image = state === "soil" ? "pot" : flower;
  return <img src={`/flowers/front/${image}.png`} alt="" className={`${className} object-contain`} />;
}
