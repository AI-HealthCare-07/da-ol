import { useEffect, useState } from "react";
import { Link } from "react-router";
import { extraIngredient } from "@/shared/lib/drug";
import {
    getPrescriptions,
    type PrescriptionListResponse,
    type PrescriptionTab,
    type PrescriptionSummary,
} from "@/shared/api/prescriptions";

// C-1 내 약 목록 (REQ-MED-002, 명세 5장 GET /prescriptions)
/** "2026-11-20" -> "11월 20일" */
function monthDay(ymd: string): string {
    const [, m, d] = ymd.split("-").map(Number);
    return `${m}월 ${d}일`;
}

/** 처방 묶음 헤더: "다올내과의원 ∙ 11월 20일 처방" / 처방일이 없으면 "12월 2일 등록" (명세 5장) */
function headerText(p: PrescriptionSummary): string {
    const hospital = p.hospital_name ?? "병원 이름 없음";
    const when = p.prescribed_date
        ? `${monthDay(p.prescribed_date)} 처방`
        : `${monthDay(p.created_at.slice(0, 10))} 등록`;
    return `${hospital} · ${when}`;
}


export default function MedsPage() {
    const [tab, setTab] = useState<PrescriptionTab>("active");
    const [data, setData] = useState<PrescriptionListResponse | null>(null);
    const [error, setError] = useState("");

    // [tab]: 탭 버튼이 setTab으로 tab을 바꾸면 이 effect가 다시 실행돼서 그 탭의 목록을 새로 불러옵니다.
    useEffect(() => {
        setData(null); // 이전 탭의 목록이 잠깐 보이지 않게 비우고 "불러오는 중"부터 보여 줌
        setError("");
        getPrescriptions(tab)
            .then(setData)
            .catch(() => setError("내 약을 불러오지 못했어요. 잠시 후 다시 시도해 주세요"));
    }, [tab]);

    return (
        <div className="px-5 pt-2">
            {/* 탭: 복용 중 / 복용 종료 (처방 단위, 와이어프레임 C-1). 기준은 서버가 날짜로 계산(명세 5-0 '복용 중') */}
            <div className="mb-4 grid grid-cols-2 gap-2">
                {/* as const: value를 그냥 string이 아니라 "active" | "ended"로 고정해서 setTab(PrescriptionTab)에 바로 넣을 수 있게 */}
                {([
                    { value: "active", label: "복용 중"},
                    { value: "ended", label: "복용 종료"},
                ] as const).map((t) => (
                    <button
                        key={t.value}
                        type="button"
                        onClick={() => setTab(t.value)} // tab이 바뀌면 위 useEffect([tab])가 목록을 다시 불러옴
                        aria-pressed={tab === t.value} // 화면 읽기 프로그램에 "선택됨"을 알려 줌
                        className={`tap rounded-xl border-[1.5px] ${
                            tab === t.value ? "border-leaf bg-leaf-soft font-bold text-leaf" : "border-line bg-white"
                        }`}
                    >
                        {t.label}
                    </button>
                ))}
            </div>
            {error && <p className="py-10 text-center text-ink-sub">{error}</p>}
            {!error && !data && <p className="py-10 text-center text-ink-sub">불러오는 중...</p>}
            {data && data.items.length === 0 && (
                <div className="py-16 text-center">
                    <p className="text-lg">등록한 약이 없어요</p>
                    <Link to="/register" className="tap mt-6 inline-flex items-center rounded-2xl bg-leaf px-6 text-lg font-bold text-white">
                        처방 등록하기
                    </Link>
                </div>
            )}
            {data?.items.map((p) => (
                <section key={p.prescription_id} className="mb-4 rounded-2xl bg-white p-4 shadow-sm">
                    {/*처방 묶음 헤더 */}
                    <div className="flex items-center justify-between gap-2">
                        <h2 className="font-bold">{headerText(p)}</h2>
                        <Link to={`/guides/${p.prescription_id}`} className="tap flex-none text-[15px] text-leaf underline">
                            가이드 보기
                        </Link>
                    </div>
                    {p.needs_check_count > 0 && <p className="mt-1 text-[14px] text-sun-ink">복용 조건 확인 필요</p>}

                    {/* 약 카드: 누르면 C-2 약 상세 */}
                    {p.items.map((it) => (
                        <Link
                            key={it.prescription_item_id}
                            to={`/meds/items/${it.prescription_item_id}`}
                            className="mt-2 block rounded-xl bg-[#faf6ee] px-4 py-3"
                        >
                            <p className="font-bold">
                                {it.drug_name}
                                {/* 상품명에 성분명이 이미 들어 있으면 따로 붙이지 않음 */}
                                {extraIngredient(it.drug_name, it.ingredient_name) && (
                                    <span className="font-normal text-ink-sub"> ({it.ingredient_name})</span>
                                )}
                            </p>
                            <p className="text-[15px] text-ink-sub">
                                {it.condition_summary} · {it.remaining_days > 0 ? `${it.remaining_days}일 남음` : "복용 끝"}
                            </p>
                        </Link>
                    ))}
                </section>
            ))}
        </div>
    );
}
