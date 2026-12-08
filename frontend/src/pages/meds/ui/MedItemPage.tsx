import { type SyntheticEvent, useCallback, useEffect, useState } from "react";
import { useParams } from "react-router";
import { DoseConditionPicker } from "@/features/prescription";
import { ApiError } from "@/shared/api/client";
import { extraIngredient } from "@/shared/lib/drug";
import { getPrescriptionItem, type PrescriptionItemDetail } from "@/shared/api/prescriptions";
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

const HEADER_HEIGHT = 56; // 상단 헤더(h-14). 펼친 섹션 제목 줄이 이 아래에 붙음

/**
 * 섹션을 접었을 때 제목 줄이 화면 위로 밀려나 있으면 제목이 보이는 곳으로 스크롤을 돌려줍니다.
 * 긴 원문 중간에서 접으면 화면이 아래쪽에 남아 방금 접은 곳을 잃어버리기 때문입니다.
 * onToggle은 열고 닫힌 "뒤"에 불려서 open이 false면 방금 접은 것
 */
function keepSummaryInView(e: SyntheticEvent<HTMLDetailsElement>) {
    const details = e.currentTarget;
    if (details.open) return;
    const top = details.getBoundingClientRect().top; // 화면 맨 위에서 섹션까지 거리(위로 밀려 있으면 음수)
    if (top < HEADER_HEIGHT) window.scrollTo({ top: window.scrollY + top - HEADER_HEIGHT - 8, behavior: "smooth" });
}

export default function MedItemPage() {
    // 주소 /meds/items/62 → itemId = "62" (글자). 훅(use...)은 컴포넌트 맨 위에서만 부를 수 있어서 여기서 꺼내 둠
    const { itemId } = useParams();
    const [item, setItem] = useState<PrescriptionItemDetail | null>(null);
    const [error, setError] = useState("");

    // [itemId]: 같은 화면에서 다른 약으로 이동하면(주소 번호가 바뀌면) 다시 불러옵니다.
    // 비워 두면 처음 한 번만 불러와서 이전 약 정보가 계속 보입니다.
    const load = useCallback(() => {
        getPrescriptionItem(Number(itemId)) // API는 숫자를 받아서 글자를 숫자로 바꿈
            .then(setItem)
            // 다른 회원의 약·없는 약은 서버가 404와 "약 정보를 찾을 수 없어요"를 보내서 그 문구를 그대로 보여 줌
            .catch((e: unknown) => setError(e instanceof ApiError ? e.message : "약 정보를 불러오지 못했어요"));
    }, [itemId]);
    useEffect(load, [load]);

    if (error) return <p className="px-5 py-10 text-center text-ink-sub">{error}</p>;
    if (!item) return <p className="px-5 py-10 text-center text-ink-sub">불러오는 중...</p>;

    return (
        <div className="px-5 pt-2 pb-10">
            {/* 1. 상단: 약 이미지 + 상품명(성분명) + 제조사 */}
            <section className="flex items-center gap-4">
                {item.image_url ? (
                    <img src={item.image_url} alt="" className="h-20 w-20 flex-none rounded-xl bg-white object-contain" />
                ) : (
                    <div className="flex h-20 w-20 flex-none items-center justify-center rounded-xl bg-white text-3xl">💊</div>
                )}
                <div>
                    <h2 className="text-xl font-bold">{item.drug_name}</h2>
                    {/* 성분명·제조사는 공공데이터에 없는 약이면 null이라 숨김 */}
                    {/* 상품명에 성분명이 이미 들어 있으면 줄을 따로 두지 않음 */}
                    {extraIngredient(item.drug_name, item.ingredient_name) && <p className="text-ink-sub">{item.ingredient_name}</p>}
                    {item.company && <p className="text-[14px] text-ink-sub">{item.company}</p>}
                </div>
            </section>

            {/* 2. 내 복용 정보 */}
            <section className="mt-5 rounded-2xl bg-white p-4 shadow-sm">
                <h3 className="font-bold">내 복용 정보</h3>
                <p className="mt-1">
                    {item.dose_per_time.text} · {item.condition_summary}
                </p>
                <p className="text-[15px] text-ink-sub">
                    {item.remaining_days > 0 ? `${item.remaining_days}일 남음` : "복용 끝"} ({item.start_date} ~ {item.end_date})
                </p>
                <ul className="mt-3 space-y-1.5">
                    {item.doses.map((d) => (
                        // 필요시 약은 doses가 []라 회차 줄이 없음
                        <li key={d.condition_id} className="text-[15px]">
                            <div className="flex justify-between">
                                <span>{d.dose_no}회차 · {d.condition_label}</span>
                                <span className={d.dose_time ? "" : "text-sun-ink"}>{d.dose_time ?? "시각 확인 필요" /* 복용 조건 확인 필요 회차는 시각을 계산할 수 없어서 null */}</span>
                            </div>
                            {/* 확인 필요 회차마다 고르기 칩. 저장할 때마다 약 상세를 다시 불러옴(명세 5장 C-2 비고, 6장) */}
                            {d.reason && (
                                <div className="mt-2 mb-1">
                                    <DoseConditionPicker conditionId={d.condition_id} reason={d.reason} onSaved={load} />
                                </div>
                            )}
                        </li>
                    ))}
                </ul>
            </section>

            {/* 3. 약 정보 (접기·펼치기) */}
            {item.drug_info ? (
                <section className="mt-5 rounded-2xl bg-white p-4 shadow-sm">
                    <h3 className="font-bold">약 정보</h3>
                    {INFO_SECTIONS.map(([key, label]) => {
                        // !: 바깥에서 drug_info가 있는지 확인했지만, map 안쪽 함수까지는 TypeScript가 그 확인을 따라오지 못해서 붙임
                        const text = item.drug_info![key];
                        if (!text) return null; // 비어 있는 칸은 섹션째 숨김 (명세 5장)
                        return (
                            // <details>/<summary>: HTML 기본 접기·펼치기. useState 없이 summary를 누르면 열리고 닫힘
                            // summary에 flex를 주면 브라우저 기본 ▶ 표시가 사라져서 ▾를 직접 그림.
                            // group: 자식이 부모(details) 상태를 따라가게 하는 표시. 열리면(open) group-open:rotate-180으로 ▾를 뒤집음
                            // 펼치면 제목 줄이 sticky로 헤더(top-14) 바로 아래에 붙어 따라와서, 긴 원문 중간에서도 바로 접을 수 있음.
                            // sticky는 부모(details) 안에서만 붙어 있어서 그 섹션을 다 내려가면 자연스럽게 같이 올라감. bg-white는 아래 글자가 비치지 않게
                            <details key={key} className="group mt-2 border-t border-line pt-2" onToggle={keepSummaryInView}>
                                <summary className="tap flex cursor-pointer items-center justify-between bg-white font-bold group-open:sticky group-open:top-14 group-open:z-[5]">
                                    {label}
                                    <span className="flex items-center gap-1 text-[14px] font-normal text-ink-sub">
                                        <span className="hidden group-open:inline">접기</span> {/* 펼쳤을 때만 '접기' 글자 */}
                                        <span aria-hidden className="text-base transition-transform group-open:rotate-180">▾</span> {/* aria-hidden: 화면 읽기 프로그램이 기호를 읽지 않게 */}
                                    </span>
                                </summary>
                                <p className="mt-1 whitespace-pre-line text-[15px] leading-7 text-ink-sub">{text}</p>
                            </details>
                        );
                    })}
                    {/* 4. 출처 */}
                    <p className="mt-4 text-[13px] text-ink-sub">
                        출처: {item.drug_info.source_name} · {item.drug_info.data_fetched_at} 기준
                    </p>
                </section>
            ) : (
                <p className="mt-5 rounded-2xl bg-white p-4 text-center text-ink-sub">이 약은 안내 정보가 없어요</p>
            )}

            <ScrollTopButton />
        </div>
    );
}