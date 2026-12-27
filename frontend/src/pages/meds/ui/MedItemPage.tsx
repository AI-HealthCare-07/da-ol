import { type SyntheticEvent, useEffect, useState } from "react";
import { Link, useParams } from "react-router";
import { DoseConditionPicker, DoseTimeEditor, type EditableDose } from "@/features/prescription";
import { ApiError } from "@/shared/api/client";
import { extraIngredient, remainingLabel } from "@/shared/lib/drug";
import { useRoutineToday } from "@/shared/lib/useRoutineToday";
import IntakeIcon from "@/shared/ui/IntakeIcon";
import { getPrescriptionItem, type PrescriptionItemDetail } from "@/shared/api/prescriptions";
import { notifyDoseChanged } from "../doseChanges";
import DrowsinessBadge from "./DrowsinessBadge";
import MissedDoseNotice from "./MissedDoseNotice";
import ScrollTopButton from "./ScrollTopButton";

// C-2 약 상세 (REQ-MED-002, 명세 5장 GET /prescription-items/{prescription_item_id})

// 약 정보 섹션 순서 (와이어프레임 C-2). 키는 drug_info 칸 이름 그대로
// as const: 키를 그냥 string이 아니라 정확한 칸 이름으로 고정해서 drug_info[key]에 바로 쓸 수 있게
const INFO_SECTIONS = [
  ["efficacy", "효능"],
  ["usage_text", "용법·용량"],
  ["precautions", "주의사항"],
  ["side_effects", "주요 부작용"],
  ["storage_method", "보관법"],
] as const;

const DAY_TYPE_LABEL = { weekday: "평일", weekend: "주말" } as const; // 시각 수정 칸 이름 (주말 일과가 있을 때만 붙임)

const HEADER_HEIGHT = 56; // 상단 헤더(h-14). 펼친 섹션 제목 줄이 이 아래에 붙음

function scrollToPosition(top: number) {
  const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  window.scrollTo({ top, behavior: reducedMotion ? "instant" : "smooth" });
}

/**
 * 섹션을 접었을 때 제목 줄이 화면 위로 밀려나 있으면 제목이 보이는 곳으로 스크롤을 돌려줍니다.
 * 긴 원문 중간에서 접으면 화면이 아래쪽에 남아 방금 접은 곳을 잃어버리기 때문입니다.
 * onToggle은 열고 닫힌 "뒤"에 불려서 open이 false면 방금 접은 것
 */
function keepSummaryInView(e: SyntheticEvent<HTMLDetailsElement>) {
  const details = e.currentTarget;
  if (details.open) return;
  const top = details.getBoundingClientRect().top; // 화면 맨 위에서 섹션까지 거리(위로 밀려 있으면 음수)
  if (top < HEADER_HEIGHT) scrollToPosition(window.scrollY + top - HEADER_HEIGHT - 8);
}

export default function MedItemPage() {
  // 주소 /meds/items/62 → itemId = "62" (글자). 훅(use...)은 컴포넌트 맨 위에서만 부를 수 있어서 여기서 꺼내 둠
  const { itemId } = useParams();
  const [item, setItem] = useState<PrescriptionItemDetail | null>(null);
  const [failedImageUrl, setFailedImageUrl] = useState<string | null>(null);
  const [error, setError] = useState<{ message: string; missing: boolean } | null>(null);
  const [revision, setRevision] = useState(0);
  const today = useRoutineToday(); // 남은 기간 문구의 '시작 전' 판단(서버 remaining_days와 같은 오늘)
  const [editing, setEditing] = useState(false); // [복용 시각 수정]을 눌러 시각 수정 칸을 연 상태 (REQ-MED-010)

  // 저장 후 갱신과 오류 재시도 모두 상세 조회만 요청한다.
  function load() {
    setError(null);
    setRevision((n) => n + 1);
  }

  useEffect(() => {
    let active = true;
    getPrescriptionItem(Number(itemId))
      .then((detail) => {
        if (active) setItem(detail);
      })
      .catch((e: unknown) => {
        if (!active) return;
        setItem(null);
        setEditing(false);
        setError({
          message: e instanceof ApiError ? e.message : "약 정보를 불러오지 못했어요",
          missing: e instanceof ApiError && e.status === 404,
        });
      });
    return () => { active = false; };
  }, [itemId, revision]);

  if (error) return (
    <div className="mx-4 mt-2 space-y-4 rounded-3xl bg-white px-4 py-6 text-center shadow-card">
      <p role="alert" className="text-balance font-bold">{error.message}</p>
      {error.missing ? (
        <Link to="/meds" replace className="tap inline-flex items-center rounded-2xl olive-action px-6 font-bold">
          내 약 목록으로
        </Link>
      ) : (
        <button type="button" className="tap rounded-2xl olive-action px-6 font-bold" onClick={load}>
          다시 불러오기
        </button>
      )}
    </div>
  );
  if (!item) return (
    <div role="status" className="space-y-4 px-4 pt-2 pb-6">
      <div className="flex items-center gap-4 rounded-3xl bg-olive-soft p-4">
        <span aria-hidden="true" className="size-20 rounded-2xl bg-white max-[359px]:size-16" />
        <span className="font-bold text-olive-ink">불러오는 중…</span>
      </div>
      <div aria-hidden="true" className="space-y-4 rounded-3xl bg-white p-4 shadow-card">
        <div className="h-6 w-28 rounded-lg bg-surface-muted" />
        <div className="h-5 w-2/3 rounded-lg bg-surface-muted" />
        <div className="h-8 w-1/2 rounded-lg bg-surface-muted" />
        <div className="h-12 rounded-2xl bg-cream" />
      </div>
    </div>
  );

  // 시각을 바꿀 수 있는 칸: 시각이 정해진 시간표 행마다 하나. 끝난 약은 서버가 422라 버튼을 숨김(와이어프레임 C-2)
  // 주말 일과가 있으면 회차마다 평일·주말 행이 따로 있어서, 오늘이 무슨 요일이든 둘 다 고칠 수 있게 칸을 나눔(#341 리뷰 질문 1)
  const editable: EditableDose[] =
    item.end_date >= today
      ? item.doses.flatMap((d) =>
          d.schedules.flatMap((s) =>
            s.dose_time
              ? [{
                  scheduleId: s.schedule_id,
                  label: `${d.dose_no}회차 · ${d.condition_label}${d.schedules.length > 1 ? ` · ${DAY_TYPE_LABEL[s.day_type]}` : ""}`,
                  time: s.dose_time,
                  isAdjusted: s.is_adjusted,
                }]
              : [],
          ),
        )
      : [];

  return (
    <div className="space-y-4 px-4 pt-2 pb-6 [overflow-wrap:anywhere]">
      {/* 1. 상단: 약 이미지 + 상품명(성분명) + 제조사 */}
      <section className="flex items-center gap-4 rounded-3xl bg-olive-soft p-4">
        {item.image_url && item.image_url !== failedImageUrl ? (
          <img
            src={item.image_url}
            alt=""
            onError={() => setFailedImageUrl(item.image_url)}
            className="size-20 flex-none rounded-2xl max-[359px]:size-16 bg-white object-contain"
          />
        ) : (
          <span aria-hidden="true" className="grid size-20 shrink-0 place-items-center rounded-2xl bg-white max-[359px]:size-16">
            <IntakeIcon taken={false} className="size-14 max-[359px]:size-12" />
          </span>
        )}
        <div className="min-w-0 space-y-1">
          <h2 className="text-balance text-lg font-bold text-olive-ink">{item.drug_name}</h2>
          {/* 성분명·제조사는 공공데이터에 없는 약이면 null이라 숨김 */}
          {/* 상품명에 성분명이 이미 들어 있으면 줄을 따로 두지 않음 */}
          {extraIngredient(item.drug_name, item.ingredient_name) && <p className="text-ink-sub">{item.ingredient_name}</p>}
          {item.company && <p className="text-base text-ink-sub">{item.company}</p>}
        </div>
      </section>

      {/* 졸음·어지러움 주의 (이슈 #77): 배지 + 근거가 된 주의사항 원문 줄. 문구를 지어내지 않고 원문을 그대로 보여 줌 */}
      {item.drowsiness_label && (
        <section className="rounded-3xl bg-white p-4 shadow-card">
          <DrowsinessBadge label={item.drowsiness_label} />
          <p className="mt-2 text-base font-bold">약 주의사항에 이런 내용이 있어요</p>
          <ul className="mt-2 space-y-2 rounded-xl bg-whitegold-light p-2 leading-7">
            {item.drowsiness_lines.map((line) => (
              <li key={line}>{line}</li>
            ))}
          </ul>
        </section>
      )}

      {/* 2. 내 복용 정보 */}
      <section className="rounded-3xl bg-white p-4 shadow-card">
        <div className="flex flex-wrap items-start justify-between gap-x-2 gap-y-4">
          <h3 className="text-lg font-bold">내 복용 정보</h3>
          {editable.length > 0 && !editing && (
            <button type="button" className="tap -mt-2 rounded-full bg-leaf-soft px-4 font-bold text-olive-ink hover:bg-olive-soft max-[359px]:px-2" onClick={() => setEditing(true)}>
              복용 시각 수정
            </button>
          )}
        </div>
        <p className="mt-2 text-base font-medium">
          {item.dose_per_time.text} · {item.condition_summary}
        </p>
        <p className="mt-2 flex flex-wrap items-center gap-2 tabular-nums">
          <span className={`rounded-full px-4 py-2 font-bold ${item.remaining_days === 0 ? "bg-surface-muted text-ink-sub" : "bg-leaf-soft text-olive-ink"}`}>
            {remainingLabel(item.start_date, item.remaining_days, today)}
          </span>
          <span className="text-ink-sub">{item.start_date} ~ {item.end_date}</span>
        </p>
        <MissedDoseNotice count={item.missed_doses} />
        <ul className="mt-4 divide-y divide-line rounded-2xl bg-cream px-4 empty:hidden">
          {item.doses.map((d) => (
            // 필요시 약은 doses가 []라 회차 줄이 없음
            <li key={d.condition_id} className="py-2">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="break-keep text-ink-sub">{d.dose_no}회차 · {d.condition_label}</span>
                <span className={`ml-auto font-bold tabular-nums ${d.dose_time ? "text-base text-olive-ink" : "rounded-lg bg-whitegold-light px-2 py-1 text-sun-ink"}`}>
                  {d.dose_time ?? "시각 확인 필요" /* 복용 조건 확인 필요 회차는 시각을 계산할 수 없어서 null */}
                  {d.is_adjusted && <span className="ml-2 text-base font-normal text-ink-sub">(직접 바꿈)</span>}
                </span>
              </div>
              {/* 확인 필요 회차마다 고르기 칩. 저장할 때마다 약 상세를 다시 불러옴(명세 5장 C-2 비고, 6장) */}
              {d.reason && (
                <div className="my-2">
                  <DoseConditionPicker
                    conditionId={d.condition_id}
                    reason={d.reason}
                    onSaved={() => {
                      notifyDoseChanged(item.prescription.prescription_id, "condition");
                      load();
                    }}
                  />
                </div>
              )}
            </li>
          ))}
        </ul>
        {/* 시각 수정 (REQ-MED-010). 저장할 때마다 약 상세를 다시 불러와 시각·직접 바꿈 표시를 서버 값으로 맞춤 */}
        {editing && editable.length > 0 && (
          <div className="mt-4 border-t border-line pt-4">
            <DoseTimeEditor
              doses={editable}
              today={today}
              onSaved={() => {
                notifyDoseChanged(item.prescription.prescription_id, "time");
                load();
              }}
              onClose={() => setEditing(false)}
            />
          </div>
        )}
      </section>

      {/* 3. 약 정보 (접기·펼치기) */}
      {item.drug_info ? (
        <section className="rounded-3xl bg-white p-4 shadow-card">
          <h3 className="text-lg font-bold">약 정보</h3>
          {INFO_SECTIONS.map(([key, label]) => {
            // !: 바깥에서 drug_info가 있는지 확인했지만, map 안쪽 함수까지는 TypeScript가 그 확인을 따라오지 못해서 붙임
            const text = item.drug_info![key];
            if (!text) return null; // 비어 있는 칸은 섹션째 숨김 (명세 5장)
            return (
              // <details>/<summary>: HTML 기본 접기·펼치기. useState 없이 summary를 누르면 열리고 닫힘
              // summary에 flex를 주면 브라우저 기본 ▶ 표시가 사라져서 화살표를 직접 그림.
              // group: 자식이 부모(details) 상태를 따라가게 하는 표시. 열리면(open) group-open:rotate-180으로 화살표를 뒤집음
              // 펼치면 제목 줄이 sticky로 헤더(top-14) 바로 아래에 붙어 따라와서, 긴 원문 중간에서도 바로 접을 수 있음.
              // sticky는 부모(details) 안에서만 붙어 있어서 그 섹션을 다 내려가면 자연스럽게 같이 올라감. bg-white는 아래 글자가 비치지 않게
              <details key={key} className="group border-b border-line first-of-type:mt-2" onToggle={keepSummaryInView}>
                <summary className="tap flex cursor-pointer items-center justify-between bg-white py-2 text-base font-bold group-open:text-olive-ink group-open:sticky group-open:top-14 group-open:z-[5]">
                  {label}
                  <span className="flex items-center gap-2 text-base font-normal text-olive">
                    <span className="hidden group-open:inline">접기</span> {/* 펼쳤을 때만 '접기' 글자 */}
                    <svg aria-hidden="true" viewBox="0 0 16 16" className="size-5 transition-transform group-open:rotate-180 motion-reduce:transition-none">
                      <path d="m3 6 5 5 5-5" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
                    </svg>
                  </span>
                </summary>
                {key === "usage_text" && (
                  <p className="mb-2 rounded-xl bg-leaf-soft px-4 py-2 font-bold text-olive-ink">실제 복용은 위의 내 복용 정보를 따라 주세요</p>
                )}
                <p className="pb-4 leading-7 whitespace-pre-line">{text}</p>
              </details>
            );
          })}
          {/* 4. 출처 */}
          <p className="mt-4 break-keep text-base text-ink-sub">
            출처: {item.drug_info.source_name} · {item.drug_info.data_fetched_at} 기준
          </p>
        </section>
      ) : (
        <p className="rounded-3xl bg-white px-4 py-6 text-center text-ink-sub shadow-card">이 약은 안내 정보가 없어요</p>
      )}

      <ScrollTopButton onClick={() => scrollToPosition(0)} />
    </div>
  );
}
