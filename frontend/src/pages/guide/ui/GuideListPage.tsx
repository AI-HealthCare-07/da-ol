import { useEffect, useState } from "react";
import LoadStatus from "@/shared/ui/LoadStatus";
import { Link, useParams } from "react-router";
import { monthDay } from "@/shared/lib/date";
import { getGuides, type GuideListItem, type GuideListResponse, type GuideStatus } from "../api/guide";

// D-1 가이드 목록 (REQ-GUIDE-004, 명세 7-3 GET /guides)

const IN_PROGRESS = { label: "만드는 중", tone: "bg-whitegold-light text-sun-ink" };
const DONE = { label: "완료", tone: "bg-leaf-soft text-leaf" };
const STATUS_BADGE: Record<GuideStatus, { label: string; tone: string }> = {
  generating: IN_PROGRESS,
  verifying: IN_PROGRESS,
  completed: DONE,
  completed_with_replacements: DONE,
  failed: { label: "다시 시도 필요", tone: "bg-[#efe9de] text-ink-sub" },
};

/** "가상내과의원 · 11월 20일 처방" / 처방일이 없으면 "12월 2일 등록" */
function cardTitle(g: GuideListItem): string {
  const hospital = g.hospital_name ?? "병원 이름 없음";
  const when = g.prescribed_date ? `${monthDay(g.prescribed_date)} 처방` : `${monthDay(g.created_at.slice(0, 10))} 등록`;
  return `${hospital} · ${when}`;
}

export default function GuideListPage() {
  const { prescriptionId: openId } = useParams(); // 데스크톱 두 칸에서 오른쪽에 열린 처방 (목록만 볼 때는 없음)
  const [data, setData] = useState<GuideListResponse | null>(null);
  const [error, setError] = useState("");

  const [retry, setRetry] = useState(0);
  useEffect(() => {
    let active = true;
    getGuides()
      .then((response) => { if (active) setData(response); })
      .catch(() => { if (active) setError("가이드 목록을 불러오지 못했어요. 잠시 후 다시 시도해 주세요"); });
    return () => { active = false; };
  }, [retry]);

  if (error) return <LoadStatus error={error} onRetry={() => {
    setError("");
    setRetry((n) => n + 1);
  }} />;
  if (!data) return <LoadStatus />;

  if (data.items.length === 0) {
    return (
      <div className="px-4 py-6 text-center">
        <p className="text-lg">처방을 등록하면 가이드가 만들어져요</p>
        <Link to="/register" className="tap mt-6 inline-flex items-center rounded-2xl bg-leaf px-6 text-lg font-bold text-white">
          처방 등록하기
        </Link>
      </div>
    );
  }

  return (
    <ul className="space-y-2 px-4 pt-2">
      {data.items.map((g) => {
        const badge = STATUS_BADGE[g.status];
        const open = openId === String(g.prescription_id);
        return (
          <li key={g.prescription_id}>
            <Link
              to={`/guides/${g.prescription_id}`}
              replace={openId !== undefined} // 두 칸에서 다른 처방으로 바꿀 때는 기록을 쌓지 않아 ‹ 한 번에 목록으로 돌아감
              aria-current={open ? "page" : undefined}
              className={`tap flex items-center justify-between gap-2 rounded-2xl bg-white p-4 shadow-sm ${open ? "ring-2 ring-leaf" : ""}`}
            >
              <div>
                <p className="font-bold">{cardTitle(g)}</p>
                <p className="mt-2 text-[15px] text-ink-sub">약 {g.drug_count}개</p>
              </div>
              <span className={`flex-none rounded-full px-4 leading-7 text-[14px] font-bold ${badge.tone}`}>{badge.label}</span>
            </Link>
          </li>
        );
      })}
    </ul>
  );
}
