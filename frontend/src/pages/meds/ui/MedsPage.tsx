import { useEffect, useState } from "react";
import { Link } from "react-router";
import { extraIngredient } from "@/shared/lib/drug";
import {
    getPrescription,
    getPrescriptions,
    type PrescriptionDetail,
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
    // 처방 상세 (와이어프레임 C-1 '헤더를 펼치면'): 한 번에 하나만 펼침. null = 모두 접힘
    const [openId, setOpenId] = useState<number | null>(null);
    // 불러온 처방 상세 (처방 번호 → 상세). 한 번 불러온 처방은 다시 펼쳐도 또 부르지 않으려고 모아 둠
    const [details, setDetails] = useState<Record<number, PrescriptionDetail>>({});

    // [tab]: 탭 버튼이 setTab으로 tab을 바꾸면 이 effect가 다시 실행돼서 그 탭의 목록을 새로 불러옵니다.
    useEffect(() => {
        setData(null); // 이전 탭의 목록이 잠깐 보이지 않게 비우고 "불러오는 중"부터 보여 줌
        setError("");
        getPrescriptions(tab)
            .then(setData)
            .catch(() => setError("내 약을 불러오지 못했어요. 잠시 후 다시 시도해 주세요"));
    }, [tab]);

    /** 처방 묶음 헤더를 눌렀을 때: 펼친 걸 또 누르면 접고, 처음 펼칠 때만 GET /prescriptions/{id} */
    const toggle = (id: number) => {
        if (openId === id) {
            setOpenId(null);
            return;
        }
        setOpenId(id);
        if (!details[id]) {
            getPrescription(id)
                // { ...prev, [id]: d }: 기존 사전을 복사하고 id 칸만 더한 새 객체.
                // 상태를 직접 고치면(details[id] = d) React가 바뀐 걸 알아채지 못해서 항상 새 객체로 바꿔 넣음
                .then((d) => setDetails((prev) => ({ ...prev, [id]: d })))
                .catch(() => setError("처방 상세를 불러오지 못했어요"));
        }
    };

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
                    {/* 처방 묶음 헤더: 누르면 펼쳐서 약마다 회차별 복용 시각을 보여 줌 (와이어프레임 C-1 처방 상세) */}
                    <div className="flex items-center justify-between gap-2">
                        <button
                            type="button"
                            onClick={() => toggle(p.prescription_id)}
                            aria-expanded={openId === p.prescription_id} // 화면 읽기 프로그램에 펼침·접힘을 알려 줌
                            className="flex items-center gap-1 text-left font-bold"
                        >
                            {headerText(p)}
                            <span aria-hidden className={`text-ink-sub transition-transform ${openId === p.prescription_id ? "rotate-180" : ""}`}>▾</span>
                        </button>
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
                            {/* 펼친 처방이면 회차별 시각. 처방 상세 속에서 이 카드(it)와 같은 약을 약 번호로 찾음.
                                주의: p(처방)·it(약 카드)·x(상세 속 약) 세 층이라 번호를 섞지 않기. 처방 번호와 비교하면 다른 약의 회차가 붙을 수 있음
                                ?.와 ?? []: 상세를 아직 불러오는 중이면 아무것도 그리지 않음 */}
                            {openId === p.prescription_id && (
                                <ul className="mt-1.5 text-[14px]">
                                    {(details[p.prescription_id]?.items.find((x) => x.prescription_item_id === it.prescription_item_id)?.doses ?? []).map((d) => (
                                        <li key={d.condition_id}>
                                            {d.condition_label} · {d.dose_time ?? "시각 확인 필요"}
                                        </li>
                                    ))}
                                </ul>
                            )}
                        </Link>
                    ))}
                </section>
            ))}
        </div>
    );
}
