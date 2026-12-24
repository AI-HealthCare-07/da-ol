import { useEffect, useLayoutEffect, useRef, useState, type MouseEvent } from "react";
import LoadStatus from "@/shared/ui/LoadStatus";
import { Link, useLocation, useNavigationType, useParams } from "react-router";
import { monthDay } from "@/shared/lib/date";
import { DESKTOP_QUERY } from "@/shared/lib/useMediaQuery";
import { getGuides, isDone, type GuideListItem, type GuideListResponse, type GuideStatus } from "../api/guide";
import { onMedicationStatus } from "../medicationStatus";

// D-1 가이드 목록 (REQ-GUIDE-004, 명세 7-3 GET /guides)

const IN_PROGRESS = { label: "만드는 중", tone: "bg-whitegold-light text-sun-ink" };
const DONE = { label: "완료", tone: "bg-leaf-soft text-olive-ink" };
const STATUS_BADGE: Record<GuideStatus, { label: string; tone: string }> = {
  generating: IN_PROGRESS,
  verifying: IN_PROGRESS,
  completed: DONE,
  completed_with_replacements: DONE,
  failed: { label: "다시 시도 필요", tone: "bg-error-soft text-error" },
};

function guideDate(g: GuideListItem): string {
  return g.prescribed_date ? `${monthDay(g.prescribed_date)} 처방` : `${monthDay(g.created_at.slice(0, 10))} 등록`;
}

// 직접 진입해 목록이 늦게 도착해도 선택 카드가 연결될 때 한 번만 이동한다.
function revealSelectedCard(card: HTMLAnchorElement | null) {
  card?.scrollIntoView({ block: "nearest", behavior: "instant" });
}

// 상세에서 돌아오면 최신 배지를 다시 조회할 수 있도록 위치만 기억한다.
let mobilePosition: { key: string; page: number; top: number } | null = null;

export default function GuideListPage() {
  const { prescriptionId: openId } = useParams(); // 데스크톱 두 칸에서 오른쪽에 열린 처방 (목록만 볼 때는 없음)
  const { key } = useLocation();
  const navigation = useNavigationType();
  const restoring = useRef(
    navigation === "POP" && mobilePosition?.key === key && !window.matchMedia(DESKTOP_QUERY).matches
      ? mobilePosition : null,
  );
  const [data, setData] = useState<GuideListResponse | null>(null);
  const [error, setError] = useState("");

  function rememberPosition(e: MouseEvent<HTMLAnchorElement>) {
    if (!data || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey || window.matchMedia(DESKTOP_QUERY).matches) return;
    mobilePosition = { key, page: data.page, top: window.scrollY };
  }

  // 두 칸에서 처방을 바꾸면 왼쪽 목록의 스크롤은 유지하고 오른쪽은 처음부터 보여 준다.
  useLayoutEffect(() => {
    if (openId) window.scrollTo({ top: 0, behavior: "instant" });
  }, [openId]);

  // 목록 응답이 늦게 도착해도 상세에서 확인한 상태를 유지한다.
  const [statuses, setStatuses] = useState<Record<number, GuideStatus>>({});
  useEffect(() => onMedicationStatus((id, status) => {
    setStatuses((prev) => prev[id] === status ? prev : { ...prev, [id]: status });
  }), []);

  const [request, setRequest] = useState<{ page: number } | null>({ page: 1 });
  useLayoutEffect(() => {
    if (request || !restoring.current) return;
    window.scrollTo({ top: restoring.current.top, behavior: "instant" });
    restoring.current = null;
  }, [request]);

  useEffect(() => {
    if (!request) return;
    let active = true;
    getGuides(request.page)
      .then((response) => {
        if (!active) return;
        setData((prev) => {
          if (!prev || response.page === 1) return response;
          // 조회 사이에 처방 순서가 바뀌어도 같은 카드는 한 번만 표시한다.
          const items = new Map(prev.items.map((g) => [g.prescription_id, g]));
          for (const guide of response.items) items.set(guide.prescription_id, guide);
          return { ...response, items: Array.from(items.values()) };
        });
        const more = response.page < (restoring.current?.page ?? 1) && response.page * response.size < response.total;
        setRequest(more ? { page: response.page + 1 } : null);
      })
      .catch(() => { if (active) setError("가이드 목록을 불러오지 못했어요. 잠시 후 다시 시도해 주세요"); });
    return () => { active = false; };
  }, [request]);

  // 열린 상세는 자체 조회한다. 다른 처방으로 이동하면 진행 중인 배지만 목록에서 갱신한다.
  useEffect(() => {
    if (!data || request) return;
    const pending = new Set<number>();
    const pages = new Set<number>();
    data.items.forEach(({ prescription_id: id, status }, index) => {
      if (String(id) === openId || isDone(statuses[id] ?? status)) return;
      pending.add(id);
      pages.add(Math.floor(index / data.size) + 1);
    });
    if (!pending.size) return;

    let active = true;
    let timer: number;
    const refresh = async () => {
      if (document.visibilityState === "visible") {
        const results = await Promise.allSettled(Array.from(pages, (page) => getGuides(page)));
        if (!active) return;
        const updates: Record<number, GuideStatus> = {};
        for (const result of results) {
          if (result.status !== "fulfilled") continue;
          for (const { prescription_id: id, status } of result.value.items) {
            if (pending.has(id) && statuses[id] !== status) updates[id] = status;
          }
        }
        if (Object.keys(updates).length) {
          // 새 상세 응답이 먼저 반영됐으면 다음 주기에 다시 확인한다.
          setStatuses((prev) => prev === statuses ? { ...prev, ...updates } : prev);
          return;
        }
      }
      timer = window.setTimeout(refresh, 3000);
    };
    timer = window.setTimeout(refresh, 3000);
    return () => {
      active = false;
      window.clearTimeout(timer);
    };
  }, [data, openId, request, statuses]);

  const retry = () => {
    if (!request) return;
    setError("");
    setRequest({ page: request.page });
  };
  if (!data) return error ? <LoadStatus error={error} onRetry={retry} /> : <LoadStatus />;

  return (
    <div className="px-4 pt-2 pb-6">
      {openId && <h1 className="mb-4 text-[30px] leading-tight font-black">가이드</h1>}
      {data.items.length === 0 ? (
        <div className="rounded-3xl bg-white px-4 py-6 text-center shadow-card">
          <p className="break-keep text-lg font-semibold text-ink-sub">처방을 등록하면 가이드가 만들어져요</p>
          <Link to="/register" className="tap mt-6 inline-flex items-center rounded-2xl bg-olive px-6 text-lg font-bold text-white">
            처방 등록하기
          </Link>
        </div>
      ) : (
        <ul className="space-y-6">
          {data.items.map((g) => {
            const badge = STATUS_BADGE[statuses[g.prescription_id] ?? g.status];
            const open = openId === String(g.prescription_id);
            const hospital = g.hospital_name?.trim() || "병원 이름 없음";
            const date = guideDate(g);
            return (
              <li key={g.prescription_id}>
                <Link
                  ref={open ? revealSelectedCard : undefined}
                  onClick={rememberPosition}
                  to={`/guides/${g.prescription_id}`}
                  state={{ guidePrescription: { id: g.prescription_id, hospital, date } }}
                  replace={openId !== undefined} // 두 칸에서 다른 처방으로 바꿀 때는 기록을 쌓지 않아 ‹ 한 번에 목록으로 돌아감
                  aria-current={open ? "page" : undefined}
                  className={`tap block scroll-my-3 rounded-3xl bg-white shadow-card ${open ? "ring-2 ring-olive" : "hover:ring-1 hover:ring-olive-line"}`}
                >
                  <div className="rounded-t-3xl bg-olive-soft p-4">
                    <h2 className="text-xl font-extrabold text-balance break-keep text-olive-ink max-[359px]:text-lg [overflow-wrap:anywhere]">
                      {hospital}
                    </h2>
                    <p className="mt-1 text-base text-ink-sub tabular-nums">{date} · 약 {g.drug_count}개</p>
                  </div>
                  <div className="flex flex-wrap items-center justify-between gap-2 p-4">
                    <span className={`rounded-full px-2 py-1 font-bold ${badge.tone}`}>{badge.label}</span>
                    <span className="flex items-center gap-2 font-bold text-olive-ink">
                      가이드 보기
                      <svg aria-hidden="true" width="12" height="16" viewBox="0 0 12 16" fill="none">
                        <path d="m3.5 3 5 5-5 5" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
                      </svg>
                    </span>
                  </div>
                </Link>
              </li>
            );
          })}
        </ul>
      )}
      {error ? (
        <div className="mt-6 flex items-center justify-between gap-2">
          <p role="alert" className="break-keep text-ink-sub">더 불러오지 못했어요</p>
          <button type="button" className="tap shrink-0 rounded-xl border border-olive-line bg-white px-4 font-bold text-olive-ink" onClick={retry}>
            다시 시도
          </button>
        </div>
      ) : data.page * data.size < data.total && (
        <button
          type="button"
          className="tap mt-6 w-full rounded-2xl border border-olive-line bg-white px-4 font-bold text-olive-ink enabled:hover:bg-leaf-soft"
          disabled={request !== null}
          onClick={() => setRequest({ page: data.page + 1 })}
        >
          {request ? "불러오는 중…" : "가이드 더 보기"}
        </button>
      )}
    </div>
  );
}
