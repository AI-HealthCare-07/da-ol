import { useEffect, useLayoutEffect, useRef, useState, type MouseEvent } from "react";
import LoadStatus from "@/shared/ui/LoadStatus";
import { Link, useLocation, useNavigate, useNavigationType, useParams } from "react-router";
import { DESKTOP_QUERY } from "@/shared/lib/useMediaQuery";
import { monthDay } from "@/shared/lib/date";
import { extraIngredient, remainingLabel } from "@/shared/lib/drug";
import { useRoutineToday } from "@/shared/lib/useRoutineToday";
import {
  getPrescription,
  getPrescriptions,
  type PrescriptionDetail,
  type PrescriptionListItem,
  type PrescriptionListResponse,
  type PrescriptionTab,
  type PrescriptionSummary,
} from "@/shared/api/prescriptions";
import { onDoseChanged } from "../doseChanges";
import DrowsinessBadge from "./DrowsinessBadge";
import type { Result } from "./PrescriptionForm";
import PrescriptionActions from "./PrescriptionActions";
import MissedDoseNotice from "./MissedDoseNotice";

// C-1 내 약 목록 (REQ-MED-002, 명세 5장 GET /prescriptions)

function MedicineHeading({ item, today }: { item: PrescriptionListItem; today: string }) {
  // 상품명 끝에 붙은 괄호는 성분 정보와 같은 줄에서 한 번만 표시한다.
  const { drug_name: name, ingredient_name } = item;
  const suffix = name.match(/^(.+?)\s*(\([^()]+\))$/);
  const title = suffix?.[1] ?? name;
  const ingredient = extraIngredient(name, ingredient_name);
  const strength = title.match(/^(.+?)(\d+(?:[./]\d+)*\s*(?:밀리그램|마이크로그램|mg|μg|g))$/i);
  return (
    <>
      <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
        <p className="min-w-0 flex-[1_1_5.6em] text-lg font-bold text-balance break-keep">
          {strength ? <>{strength[1]}<wbr />{strength[2]}</> : title}
        </p>
        <span className="ml-auto flex shrink-0 items-center gap-2 font-bold text-olive">
          <span className={`rounded-full px-4 py-2 tabular-nums ${item.remaining_days === 0 ? "bg-surface-muted text-ink-sub" : "bg-leaf-soft text-olive-ink"}`}>
            {remainingLabel(item.start_date, item.remaining_days, today)}
          </span>
          <span aria-hidden="true" className="text-xl">›</span>
        </span>
      </div>
      {(suffix || ingredient) && (
        <p className="text-base text-balance break-keep text-ink-sub">
          {suffix?.[2]}{ingredient && ` (${ingredient})`}
        </p>
      )}
    </>
  );
}

function ConditionSummary({ item }: { item: PrescriptionListItem }) {
  const { condition_summary: summary, schedule_status, reason } = item;
  if (schedule_status !== "needs_check") {
    return <p className="mt-1 text-balance break-keep text-base text-ink-sub">{summary}</p>;
  }

  // 서버 요약 끝에 붙은 확인 문구만 분리한다. 회차별로 다른 복용법은 원문을 유지한다.
  const suffix = " · 끼니 확인 필요";
  const mealOnly = summary.endsWith(suffix) && !summary.includes(",");
  const label = mealOnly ? "끼니 확인 필요"
    : summary.includes("확인 필요") ? summary
    : reason === "meal_skipped" ? "시각 확인 필요" : "복용 조건 확인 필요";
  const text = mealOnly ? summary.slice(0, -suffix.length) : label === summary ? "" : summary;
  return (
    <>
      {text && <p className="mt-1 text-balance break-keep text-base text-ink-sub">{text}</p>}
      <p className="mt-2 w-fit rounded-lg bg-whitegold-light px-2 py-1 text-base font-bold break-keep text-sun-ink">{label}</p>
    </>
  );
}

function hospitalName(p: PrescriptionSummary): string {
  return p.hospital_name?.trim() || "병원 이름 없음";
}

function prescriptionDate(p: PrescriptionSummary): string {
  return p.prescribed_date
    ? `${monthDay(p.prescribed_date)} 처방`
    : `${monthDay(p.created_at.slice(0, 10))} 등록`;
}


// 모바일 상세에서 돌아올 때만 사용한다. 약 정보는 저장하지 않고 목록과 회차를 다시 조회한다.
type ListPosition = { key: string; tab: PrescriptionTab; openId: number | null; page: number; top: number };
let mobilePosition: ListPosition | null = null;

export default function MedsPage() {
  const { prescriptionId: guideId, itemId } = useParams(); // 데스크톱 두 칸에서 오른쪽에 가이드가 열린 처방 (목록만 볼 때는 없음)
  const { state, key } = useLocation();
  const navigate = useNavigate();
  const navigation = useNavigationType();
  const [initial] = useState(() =>
    navigation === "POP" && mobilePosition?.key === key && !window.matchMedia(DESKTOP_QUERY).matches
      ? mobilePosition : null,
  );
  const restoring = useRef(initial);
  const deletedIndex = useRef<number | null>(null);
  const emptyList = useRef<HTMLParagraphElement>(null);
  const retryList = useRef<HTMLDivElement>(null);
  const editedId = useRef<number | null>(null);
  const list = useRef<HTMLDivElement>(null);
  const selectedLink = useRef<HTMLAnchorElement>(null);
  const selectionPending = useRef(false);
  const [tab, setTab] = useState<PrescriptionTab>(initial?.tab ?? (state?.medsTab === "ended" ? "ended" : "active"));
  const today = useRoutineToday(); // 남은 기간 문구의 '시작 전' 판단(서버 remaining_days와 같은 오늘)
  const [pages, setPages] = useState<PrescriptionListResponse[]>([]);
  const [request, setRequest] = useState<{ page: number } | null>({ page: 1 });
  const last = pages.at(-1);
  // 조회 사이에 처방 순서가 바뀌어 페이지 경계에 같은 처방이 와도 한 번만 표시한다.
  const prescriptions = new Map(pages.flatMap((page) => page.items.map((p) => [p.prescription_id, p] as const)));
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  // 처방 상세 (와이어프레임 C-1 '헤더를 펼치면'): 한 번에 하나만 펼침. null = 모두 접힘
  const [openId, setOpenId] = useState<number | null>(initial?.openId ?? null);
  // 불러온 처방 상세 (처방 번호 → 상세). 한 번 불러온 처방은 다시 펼쳐도 또 부르지 않으려고 모아 둠
  const [details, setDetails] = useState<Record<number, PrescriptionDetail>>({});

  const [detailError, setDetailError] = useState("");
  const [detailRetry, setDetailRetry] = useState(0);

  function rememberPosition(e: MouseEvent<HTMLAnchorElement>) {
    if (e.metaKey || e.ctrlKey || e.shiftKey || e.altKey || window.matchMedia(DESKTOP_QUERY).matches) return;
    mobilePosition = { key, tab, openId, page: last?.page ?? 1, top: window.scrollY };
  }

  // 한 열에서 두 열로 바뀌면 문서의 스크롤과 왼쪽 목록의 스크롤이 분리된다.
  useLayoutEffect(() => {
    selectionPending.current = !!(itemId || guideId);
    if (selectionPending.current) window.scrollTo({ top: 0, behavior: "instant" });
  }, [itemId, guideId]);

  // 늦게 도착한 회차가 카드 높이를 바꾸면 한 번 더 맞춘다. 이후에는 사용자가 스크롤한 위치를 유지한다.
  useLayoutEffect(() => {
    if (!selectionPending.current || !last) return;
    selectedLink.current?.scrollIntoView({ block: "nearest", behavior: "instant" });
    selectionPending.current = openId !== null && !details[openId] && !detailError;
  }, [itemId, guideId, last, openId, details, detailError]);

  // 저장 후 처방 순서와 탭이 달라질 수 있어 기존 스크롤 대신 처방 번호로 찾는다.
  useLayoutEffect(() => {
    if (editedId.current === null) return;
    if (error) {
      list.current?.querySelector('[role="alert"]')?.scrollIntoView({ block: "center" });
      return;
    }
    if (request || !last) return;
    const button = list.current?.querySelector<HTMLButtonElement>(`[data-prescription="${editedId.current}"]`);
    editedId.current = null;
    if (!button || document.querySelector("dialog[open]")) return;
    button.focus({ preventScroll: true });
    button.scrollIntoView({ block: "center", behavior: "instant" });
  }, [request, last, error]);

  // 삭제된 자리의 다음 처방으로, 마지막 항목이면 이전 처방으로 돌아간다.
  useLayoutEffect(() => {
    const index = deletedIndex.current;
    if (index === null || document.querySelector("dialog[open]")) return;
    if (error) {
      retryList.current?.querySelector("button")?.focus();
      return;
    }
    if (request || !last) return;
    deletedIndex.current = null;
    const buttons = list.current?.querySelectorAll<HTMLButtonElement>("[data-prescription]");
    const target = buttons?.[Math.min(index, buttons.length - 1)] ?? emptyList.current;
    target?.focus({ preventScroll: true });
    target?.scrollIntoView({ block: "center", behavior: "instant" });
  }, [request, last, error]);

  // 더 보기와 회차까지 그려져야 원래 스크롤 높이를 확보할 수 있다.
  useLayoutEffect(() => {
    const position = restoring.current;
    if (!position || request || !last || (openId !== null && !details[openId] && !detailError)) return;
    window.scrollTo({ top: position.top, behavior: "instant" });
    restoring.current = null;
  }, [request, last, openId, details, detailError]);

  useEffect(() => {
    if (!request) return;
    let active = true;
    getPrescriptions(tab, request.page)
      .then((response) => {
        if (!active) return;
        setPages((prev) => {
          const next = [...prev];
          next[response.page - 1] = response;
          return next;
        });
        const searching = editedId.current !== null && !response.items.some((p) => p.prescription_id === editedId.current);
        const position = deletedIndex.current;
        const needsNext = position !== null && response.page * response.size <= position;
        const more = (searching || needsNext || response.page < (restoring.current?.page ?? 1))
          && response.page * response.size < response.total;
        setRequest(more ? { page: response.page + 1 } : null);
      })
      .catch(() => {
        if (active) setError("처방을 불러오지 못했어요. 잠시 후 다시 시도해 주세요");
      });
    return () => { active = false; };
  }, [tab, request]);

  // 펼친 처방은 아래 조회를 다시 시작하고, 접어 둔 처방은 다음에 펼칠 때 불러온다.
  useEffect(() => onDoseChanged((id, change) => {
    // 조건 저장 응답은 남은 회차 수이므로 약별 요약과 확인할 약 개수는 목록에서 다시 받는다.
    if (change === "condition") {
      setError("");
      const changed = pages.find((page) => page.items.some((p) => p.prescription_id === id));
      setRequest({ page: changed?.page ?? 1 });
    }
    if (id === openId) setDetailError("");
    setDetails((prev) => {
      if (id !== openId && !prev[id]) return prev;
      const next = { ...prev };
      delete next[id];
      return next;
    });
  }), [openId, pages]);

  // 탭을 바꾸거나 다른 처방을 펼치면 이전 조회가 늦게 끝나도 무시한다.
  useEffect(() => {
    if (openId === null || details[openId]) return;
    let active = true;
    getPrescription(openId)
      .then((detail) => {
        if (active) setDetails((prev) => ({ ...prev, [openId]: detail }));
      })
      .catch(() => { if (active) setDetailError("처방 상세를 불러오지 못했어요"); });
    return () => { active = false; };
  }, [openId, details, detailRetry]);

  const changeTab = (next: PrescriptionTab) => {
    if (next === tab) return;
    // 두 칸에서 탭을 바꾸면 이전 처방의 상세 주소를 새 탭의 목록으로 교체한다.
    if (itemId || guideId) {
      void navigate("/meds", { replace: true, state: { medsTab: next } });
    }
    restoring.current = null;
    editedId.current = null;
    deletedIndex.current = null;
    setPages([]);
    setRequest({ page: 1 });
    setError("");
    setOpenId(null);
    setDetailError("");
    setNotice("");
    setTab(next);
  };

  function onPrescriptionChange(p: PrescriptionSummary, result: Result) {
    const updated = typeof result !== "string" ? result : null;
    const nextTab = updated ? (updated.is_active ? "active" : "ended") : tab;
    const selected = guideId === String(p.prescription_id)
      || p.items.some((item) => String(item.prescription_item_id) === itemId);
    if (selected || (nextTab !== tab && (guideId || itemId))) {
      void navigate("/meds", { replace: true, state: { medsTab: nextTab } });
    }
    restoring.current = null;
    editedId.current = updated?.prescription_id ?? null;
    deletedIndex.current = result === "deleted" || result === "missing"
      ? Math.max(0, Array.from(prescriptions.keys()).indexOf(p.prescription_id)) : null;
    setTab(nextTab);
    setOpenId(updated && openId === p.prescription_id ? openId : null);
    setDetails(updated ? { [updated.prescription_id]: updated } : {});
    setDetailError("");
    setError("");
    setPages([]);
    setRequest({ page: 1 });
    setNotice(result === "unknown" ? "처방이 목록에 남아 있는지 확인해 주세요."
      : result === "deleted" ? "처방을 삭제했어요."
      : result === "missing" ? "목록에서 찾을 수 없는 처방이에요." : "처방을 수정했어요.");
  }

  const toggle = (id: number) => {
    restoring.current = null;
    setDetailError("");
    setOpenId(openId === id ? null : id);
  };

  return (
    <div ref={list} className="px-4 pt-2 pb-6">
      {(guideId || itemId) && <h1 className="mb-4 text-[30px] leading-tight font-black">내 약</h1>}
      {/* 탭: 복용 중 / 복용 종료 (처방 단위, 와이어프레임 C-1). 기준은 서버가 날짜로 계산(명세 5-0 '복용 중') */}
      <div className="mb-4 grid grid-cols-2 rounded-[18px] bg-surface-muted p-1">
        {/* as const: value를 그냥 string이 아니라 "active" | "ended"로 고정해서 setTab(PrescriptionTab)에 바로 넣을 수 있게 */}
        {([
          { value: "active", label: "복용 중"},
          { value: "ended", label: "복용 종료"},
        ] as const).map((t) => (
        <button
          key={t.value}
          type="button"
          onClick={() => changeTab(t.value)} // tab이 바뀌면 위 useEffect([tab])가 목록을 다시 불러옴
          aria-pressed={tab === t.value} // 화면 읽기 프로그램에 "선택됨"을 알려 줌
          className={`tap rounded-[15px] ${
            tab === t.value ? "bg-olive font-bold text-white" : "text-ink-sub hover:bg-cream"
          }`}
        >
          {t.label}
        </button>
      ))}
    </div>
      {notice && (
        <div className="mb-4 flex items-center justify-between rounded-2xl bg-leaf-soft px-4 text-olive-ink">
          <p role="status">{notice}</p>
          <button type="button" aria-label="안내 닫기" className="tap text-xl" onClick={() => setNotice("")}>×</button>
        </div>
      )}
      {!error && !last && <LoadStatus />}
      {/* 빈 상태 (와이어프레임 C-1): 복용 종료 탭은 처방 단위로 옮겨지므로 '처방'으로 쓰고, 등록 버튼은 복용 중 탭에만 */}
      {last && prescriptions.size === 0 && (
      <div className="rounded-3xl bg-white px-4 py-6 text-center shadow-card">
        <p ref={emptyList} tabIndex={-1} className="text-base font-bold text-ink-sub">{tab === "ended" ? "복용이 끝난 처방이 없어요" : "등록한 약이 없어요"}</p>
        {tab === "active" && (
          <Link to="/register" className="tap mt-6 inline-flex items-center rounded-2xl bg-olive px-6 text-base font-bold text-white">
            처방 등록하기
          </Link>
        )}
      </div>
      )}
      {Array.from(prescriptions.values()).map((p) => (
        <section key={p.prescription_id} className={`mb-6 rounded-3xl bg-white shadow-card ${guideId === String(p.prescription_id) ? "ring-2 ring-olive" : ""}`}>
        {/* 처방 묶음 헤더: 누르면 펼쳐서 약마다 회차별 복용 시각을 보여 줌 (와이어프레임 C-1 처방 상세) */}
          <div className="flex flex-wrap items-center justify-between gap-2 rounded-t-3xl bg-olive-soft p-4">
            <button
              type="button"
              data-prescription={p.prescription_id}
              onClick={() => toggle(p.prescription_id)}
              aria-expanded={openId === p.prescription_id} // 화면 읽기 프로그램에 펼침·접힘을 알려 줌
              className="tap group min-w-0 flex-[1_1_7.5em] rounded-lg text-left"
            >
              <span className="block text-lg font-bold text-balance break-keep text-olive-ink [overflow-wrap:anywhere]">
                {hospitalName(p)}
              </span>
              <span className="mt-1 block text-base text-ink-sub">{prescriptionDate(p)}</span>
              <span className="mt-1 flex items-center gap-1 text-base font-bold text-olive-ink">
                {openId === p.prescription_id ? "복용 시각 접기" : "복용 시각 보기"}
                <svg aria-hidden="true" viewBox="0 0 16 16" className="size-5 shrink-0 transition-transform group-aria-expanded:rotate-180 motion-reduce:transition-none">
                  <path d="m3 6 5 5 5-5" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
                </svg>
              </span>
            </button>
            <div className="ml-auto flex items-center gap-2">
              <Link
                to={`/meds/guides/${p.prescription_id}`}
                ref={guideId === String(p.prescription_id) ? selectedLink : null}
                onClick={rememberPosition}
                state={{
                  medsTab: tab,
                  guidePrescription: { id: p.prescription_id, hospital: hospitalName(p), date: prescriptionDate(p) },
                }}
                replace={!!(guideId || itemId)} // 두 칸에서 다른 처방으로 바꿀 때는 기록을 쌓지 않아 ‹ 한 번에 내 약으로 돌아감
                aria-current={guideId === String(p.prescription_id) ? "page" : undefined}
                className="tap flex flex-none items-center rounded-full bg-white px-4 text-base font-bold text-olive-ink shadow-card max-[359px]:px-2 lg:max-xl:px-3 hover:bg-leaf-soft aria-[current=page]:bg-olive aria-[current=page]:text-white"
              >
                가이드 보기
                <span className="sr-only"> {hospitalName(p)} {prescriptionDate(p)}</span>
              </Link>
              <PrescriptionActions prescription={p} hospital={hospitalName(p)} date={prescriptionDate(p)} onChange={(result) => onPrescriptionChange(p, result)} />
            </div>
            {p.needs_check_count > 0 && (
              <p className="w-full text-base font-bold text-sun-ink">복용 조건 확인 필요 · 약 {p.needs_check_count}개</p>
            )}
          </div>
        {openId === p.prescription_id && !details[openId] && (
          detailError ? <LoadStatus error={detailError} onRetry={() => {
            setDetailError("");
            setDetailRetry((n) => n + 1);
          }} /> : <LoadStatus />
        )}

        {/* 약 카드: 누르면 C-2 약 상세 */}
        {p.items.map((it) => (
          <Link
            key={it.prescription_item_id}
            to={`/meds/items/${it.prescription_item_id}`}
            ref={itemId === String(it.prescription_item_id) ? selectedLink : null}
            onClick={rememberPosition}
            state={{ medsTab: tab }}
            replace={!!(guideId || itemId)}
            aria-current={itemId === String(it.prescription_item_id) ? "page" : undefined}
            className="block border-b border-line p-4 last:rounded-b-3xl last:border-b-0 hover:bg-leaf-soft aria-[current=page]:bg-leaf-soft [overflow-wrap:anywhere]"
          >
            <MedicineHeading item={it} today={today} />
            <ConditionSummary item={it} />
            {it.drowsiness_label && (
              <p className="mt-2">
                <DrowsinessBadge label={it.drowsiness_label} />
              </p>
            )}
            <MissedDoseNotice count={it.missed_doses} />
            {/* 펼친 처방이면 회차별 시각. 처방 상세 속에서 이 카드(it)와 같은 약을 약 번호로 찾음.
            주의: p(처방)·it(약 카드)·x(상세 속 약) 세 층이라 번호를 섞지 않기. 처방 번호와 비교하면 다른 약의 회차가 붙을 수 있음
            ?.와 ?? []: 상세를 아직 불러오는 중이면 아무것도 그리지 않음 */}
            {openId === p.prescription_id && (
            <ul className="mt-2 divide-y divide-line rounded-xl bg-cream px-2 text-base empty:hidden">
              {(details[p.prescription_id]?.items.find((x) => x.prescription_item_id === it.prescription_item_id)?.doses ?? []).map((d) => (
              <li key={d.condition_id} className="flex flex-wrap items-center justify-between gap-x-2 pt-2.5 pb-1.5">
                <span className="break-keep text-ink-sub">{d.condition_label}</span>
                <span className={`font-bold tabular-nums ${d.dose_time ? "text-olive-ink" : "text-sun-ink"}`}>
                  {d.dose_time ?? "시각 확인 필요"}
                </span>
              </li>
              ))}
            </ul>
            )}
          </Link>
          ))}
        </section>
      ))}
      {error && request ? (
        <div ref={retryList}>
          <LoadStatus error={error} onRetry={() => {
            setError("");
            setRequest({ page: request.page });
          }} />
        </div>
      ) : last && last.page * last.size < last.total && (
        <button
          type="button"
          className="tap w-full rounded-2xl border border-olive-line bg-white px-4 font-bold text-olive-ink enabled:hover:bg-leaf-soft"
          disabled={request !== null}
          onClick={() => setRequest({ page: last.page + 1 })}
        >
          {request ? "불러오는 중…" : "처방 더 보기"}
        </button>
      )}
    </div>
  );
}
