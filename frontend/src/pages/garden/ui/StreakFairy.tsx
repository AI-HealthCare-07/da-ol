import fairy from "@/shared/assets/fairy-face.png";

export default function StreakFairy() {
  return (
    <span aria-hidden="true" className="h-16 w-12 shrink-0">
      <svg viewBox="208 75 400 555" className="block size-full">
        <image href={fairy} width="2172" height="724" />
      </svg>
    </span>
  );
}
