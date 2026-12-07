import { useEffect, useState } from "react";
import { Link } from "react-router";
import { monthDay } from "@/shared/lib/date";
import { getGuides, type GuideListItem, type GuideListResponse, type GuideStatus } from "../api/guide";

// D-1 가이드 목록 (REQ-GUIDE-004, 명세 7-3 GET /guides)

const STATUS_LABEL: Record<GuideStatus, string> = {
  generating: "만드는 중",
  verifying: "만드는 중",
  completed: "완료",
  completed_with_replacements: "완료",
  failed: "다시 시도 필요",
};

/** "가상내과의원 · 11월 20일 처방" / 처방일이 없으면 "12월 2일 등록" */
function cardTitle(g: GuideListItem): string {
  const hospital = g.hospital_name ?? "병원 이름 없음";
  const when = g.prescribed_date ? `${monthDay(g.prescribed_date)} 처방` : `${monthDay(g.created_at.slice(0, 10))} 등록`;
  return `${hospital} · ${when}`;
}

export default function GuideListPage() {
  const [data, setData] = useState<GuideListResponse | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    getGuides()
      .then(setData)
      .catch(() => setError("가이드 목록을 불러오지 못했어요. 잠시 후 다시 시도해 주세요"));
  }, []);

  if (error) return <p>{error}</p>;
  if (!data) return <p>불러오는 중...</p>;

  if (data.items.length === 0) {
    return (
      <div>
        <p>처방을 등록하면 가이드가 만들어져요</p>
        <Link to="/register" className="tap">
          처방 등록하기
        </Link>
      </div>
    );
  }

  return (
    <ul>
      {data.items.map((g) => (
        <li key={g.prescription_id}>
          <Link to={`/guides/${g.prescription_id}`} className="tap">
            <p>{cardTitle(g)}</p>
            <p>약 {g.drug_count}개</p>
            <p>{STATUS_LABEL[g.status]}</p>
          </Link>
        </li>
      ))}
    </ul>
  );
}
