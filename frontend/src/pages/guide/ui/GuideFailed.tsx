import { useState } from "react";
import { useAuth } from "@/app/providers/AuthProvider";
import { DemoKakaoNotice } from "@/features/user";
import { ApiError } from "@/shared/api/client";
import { retryGuides, type FallbackDrug } from "../api/guide";
import sadFairy from "@/shared/assets/fairy-sad.webp";
import Fold, { FOLD_OVER } from "./Fold";

// D-2 실패 화면: 공공데이터 기본 약 정보(복약 가이드만) + 지연 안내 + [다시 시도] (명세 7-1 비고, 7-2, REQ-GUIDE-007)
// 409 GUIDE_NOT_FAILED는 이미 다시 만드는 중이거나 완성된 것이라 7-1을 다시 불러 현재 상태를 표시합니다.
// 429 DEMO_CLOSED(데모 전체 하루 AI 상한, USER-014)는 서버 문구 + [카카오로 시작하기]입니다.

const FIELDS = [
  { key: "efficacy", label: "효능" },
  { key: "usage_text", label: "용법" },
  { key: "precautions", label: "주의사항" },
] as const;

interface Props {
  prescriptionId: number;
  fallbackDrugs?: FallbackDrug[];
  onRetried: () => void; // 7-1 폴링 다시 시작
}

export default function GuideFailed({ prescriptionId, fallbackDrugs = [], onRetried }: Props) {
  const [sending, setSending] = useState(false);
  const [error, setError] = useState("");
  const [closed, setClosed] = useState("");
  const { startKakao } = useAuth();

  const retry = async () => {
    setSending(true);
    setError("");
    try {
      await retryGuides(prescriptionId);
      onRetried();
    } catch (e) {
      if (e instanceof ApiError && e.code === "GUIDE_NOT_FAILED") onRetried();
      else if (e instanceof ApiError && e.code === "DEMO_CLOSED") setClosed(e.message);
      else setError(e instanceof ApiError ? e.message : "잠시 후 다시 시도해 주세요");
    } finally {
      setSending(false);
    }
  };

  return (
    <div className="space-y-4">
      <section className="rounded-[24px] bg-white p-5 text-center shadow-[0_5px_20px_#493b210a]">
        <img src={sadFairy} alt="" width={128} height={128} className="mx-auto mb-4" />
        <p className="text-lg font-bold">가이드 생성이 지연되고 있어요</p>
        <p className="mt-2 text-ink-sub">잠시 후 다시 시도해 주세요</p>
        <button
          type="button"
          className="tap mt-6 w-full rounded-xl bg-leaf py-4 text-lg font-bold text-white"
          onClick={retry}
          disabled={sending}
        >
          {sending ? "요청하는 중..." : "다시 시도"}
        </button>
        {error && (
          <p role="alert" className="mt-2 text-[15px] text-sun-ink">
            {error}
          </p>
        )}
      </section>
      {closed && <DemoKakaoNotice message={closed} onStart={startKakao} />}
      {fallbackDrugs.map((d) => (
        <section key={d.prescription_item_id} className="rounded-[24px] bg-white p-4 shadow-[0_5px_20px_#493b210a]">
          <h2 className="-mx-4 -mt-4 mb-3 rounded-t-[24px] bg-olive-soft p-4 text-xl font-bold [overflow-wrap:anywhere] [&+*]:mt-0 [&+*]:border-t-0 [&+*]:pt-0">{d.drug_name}</h2>
          {FIELDS.map(({ key, label }) => {
            const text = d[key];
            if (!text) return null;
            return text.length > FOLD_OVER ? (
              <Fold key={key} summary={<span className="font-bold">{label}</span>}>
                {text}
              </Fold>
            ) : (
              <div key={key} className="mt-2 border-t border-line pt-2">
                <h3 className="font-bold">{label}</h3>
                <p className="mt-2 text-[15px] leading-7 text-ink-sub">{text}</p>
              </div>
            );
          })}
          {d.data_fetched_at && <p className="mt-6 text-[13px] text-ink-sub">공공데이터 · {d.data_fetched_at} 기준</p>}
        </section>
      ))}
    </div>
  );
}
