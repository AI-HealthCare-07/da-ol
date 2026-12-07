import { useState } from "react";
import { ApiError } from "@/shared/api/client";
import { retryGuides, type FallbackDrug } from "../api/guide";

// D-2 실패 화면: 공공데이터 기본 약 정보(복약 가이드만) + 지연 안내 + [다시 시도] (명세 7-1 비고, 7-2, REQ-GUIDE-007)
// 409 GUIDE_NOT_FAILED는 이미 다시 만드는 중이거나 완성된 것이라 7-1을 다시 불러 현재 상태를 보여 줘요.

const FIELDS = [
  { key: "efficacy", label: "효능" },
  { key: "usage_text", label: "용법" },
  { key: "precautions", label: "주의사항" },
] as const;
const FOLD_OVER = 100; // 공공데이터 원문은 수백 자라 이보다 길면 접어 둡니다

interface Props {
  prescriptionId: number;
  fallbackDrugs?: FallbackDrug[];
  onRetried: () => void; // 7-1 폴링 다시 시작
}

export default function GuideFailed({ prescriptionId, fallbackDrugs = [], onRetried }: Props) {
  const [sending, setSending] = useState(false);
  const [error, setError] = useState("");

  const retry = async () => {
    setSending(true);
    setError("");
    try {
      await retryGuides(prescriptionId);
      onRetried();
    } catch (e) {
      if (e instanceof ApiError && e.code === "GUIDE_NOT_FAILED") onRetried();
      else setError(e instanceof ApiError ? e.message : "잠시 후 다시 시도해 주세요");
    } finally {
      setSending(false);
    }
  };

  return (
    <div>
      {fallbackDrugs.map((d) => (
        <section key={d.prescription_item_id}>
          <h2>{d.drug_name}</h2>
          <dl>
            {FIELDS.map(({ key, label }) =>
              d[key] ? (
                <div key={key}>
                  <dt>{label}</dt>
                  <dd>
                    {d[key].length > FOLD_OVER ? (
                      <details>
                        <summary className="tap">펼쳐 보기</summary>
                        {d[key]}
                      </details>
                    ) : (
                      d[key]
                    )}
                  </dd>
                </div>
              ) : null,
            )}
          </dl>
          {d.data_fetched_at && <p>기준일 {d.data_fetched_at}</p>}
        </section>
      ))}
      <p>가이드 생성이 지연되고 있어요. 잠시 후 다시 시도해 주세요</p>
      <button type="button" className="tap" onClick={retry} disabled={sending}>
        다시 시도
      </button>
      {error && <p role="alert">{error}</p>}
    </div>
  );
}
