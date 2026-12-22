import fairy from "@/shared/assets/fairy-face.png";
import sad from "@/shared/assets/fairy-sad.webp";

export default function StreakFairy({ happy }: { happy: boolean }) {
  return (
    <span aria-hidden="true" className="relative h-16 w-12 shrink-0">
      <svg viewBox="208 75 400 555" className="block size-full">
        <image href={fairy} width="2172" height="724" />
      </svg>
      {!happy && (
        // 정면 얼굴은 고정하고 눈·입 주변만 부드럽게 겹친다.
        <svg
          viewBox="103 148 114 58"
          className="absolute top-[52%] left-[23%] h-[24%] w-[54%]"
          style={{ maskImage: "radial-gradient(ellipse closest-side, black 72%, transparent)" }}
        >
          <image href={sad} width="320" height="320" />
        </svg>
      )}
    </span>
  );
}
