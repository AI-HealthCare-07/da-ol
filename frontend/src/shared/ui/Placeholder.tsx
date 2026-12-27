import { Link } from "react-router";

// 아직 만들지 않은 화면 자리. 화면 번호는 와이어프레임 기준.
export default function Placeholder({ code, title }: { code: string; title: string }) {
  return (
    <div className="px-4 py-6 text-center">
      <p className="text-sm text-ink-sub">{code}</p>
      <h2 className="mt-2 text-xl font-bold">{title}</h2>
      {code !== "404" && <p className="mt-2 text-ink-sub">곧 만들 화면이에요.</p>}
      <Link
        replace
        to={code === "404" ? "/" : "/meds"}
        className="tap mt-6 inline-flex items-center rounded-2xl olive-action px-6 font-bold"
      >
        {code === "404" ? "홈으로 가기" : "내 약으로 가기"}
      </Link>
    </div>
  );
}
