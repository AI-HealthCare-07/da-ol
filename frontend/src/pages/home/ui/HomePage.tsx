import "./HomePage.css";
import NextDose from "./NextDose";
import DoneCheck from "@/shared/ui/DoneCheck";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import LoadStatus from "@/shared/ui/LoadStatus";
import { Link, useBlocker, useNavigate, useSearchParams } from "react-router";
import { DoseConditionPicker, DoseTimeEditor, type EditableDose } from "@/features/prescription";
import PillBox3D from "./PillBox3D";
import { ApiError } from "@/shared/api/client";
import { pickSlotIndex } from "../lib/pickSlot";
import type { HomeResponse, HomeSlot, IntakePatchResponse } from "@/shared/api/types";
import { useSwipe } from "@/shared/lib/useSwipe";
import HomeGardenNav from "@/shared/ui/HomeGardenNav";
import { setHeaderPoints } from "@/shared/lib/headerPoints";
import fairyFace from "@/shared/assets/fairy-face.png";
import IntakeIcon from "@/shared/ui/IntakeIcon";
import { getHome } from "@/shared/api/home";
import { patchIntake, patchIntakesInOrder } from "../api/home";

// A-2 홈: 회전 약통(3D) + 회차 버튼 + 지금 칸 카드 + 그 회차 약 목록
// 저장은 약 하나씩(PATCH /intakes/{intake_id}), 칸은 안의 약을 다 먹어야 완료 → 통이 돌아감
// 꽃은 서버 flower.bloomed로 보여 주고, 피어나는 애니메이션은 응답의 just_bloomed가 true일 때만

const slotName = (s: HomeSlot) => s.slot_label ?? s.scheduled_time;
const slotDoneOf = (s: HomeSlot) => s.items.every((i) => i.status === "taken");
const WEEKDAYS = ["일", "월", "화", "수", "목", "금", "토"];

export default function HomePage() {
  const [home, setHome] = useState<HomeResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [current, setCurrent] = useState(0);
  const [rotate, setRotate] = useState<"advance" | "nearest">("nearest");
  const [loadedAt, setLoadedAt] = useState(0);
  const [savePhase, setSavePhase] = useState<"idle" | "saving" | "advancing">("idle");
  const busy = savePhase !== "idle";
  // [시각 수정]으로 연 회차 (REQ-MED-010). 저장하면 홈을 다시 불러와 기록 id가 바뀔 수 있어 연 때의 값을 따로 들고 있음
  const [timeEdit, setTimeEdit] = useState<EditableDose | null>(null);
  const [bloomPhase, setBloomPhase] = useState<"idle" | "waiting" | "animating">("idle");
  const advanceTimer = useRef<number | undefined>(undefined);
  const navigate = useNavigate();
  // 오른쪽으로 밀면 내 화단 (와이어프레임 A-2). 저장 중에 넘어가면 화단이 저장 전 순응도를 보여 줄 수 있어 막음(위쪽 링크도 같음)
  // PC 사이드바에서도 저장 중 화단 이동을 막습니다.
  useBlocker(({ nextLocation }) => busy && nextLocation.pathname === "/garden");
  const swipe = useSwipe({ onSwipeRight: () => !busy && navigate("/garden") });
  // 보는 날짜는 주소 /?date=YYYY-MM-DD (없으면 오늘). 요일 칸·화단에서 바꾸고, 하단 홈 탭(/)을 누르면 오늘로 (와이어프레임 A-2·A-3)
  const [params, setParams] = useSearchParams();
  const date = params.get("date") ?? undefined;
  // 서버가 오늘(is_today)이라고 준 날짜. 2차부터 하루는 일과 기준(명세 4-10 routine_today())이라
  // 기기의 한국 날짜와 다를 수 있어서 '오늘'은 이 값으로만 판단합니다(#294). 아직 모르면 null (가짜 모드는 11/20)
  const [serverToday, setServerToday] = useState<string | null>(null);
  const serverTodayRef = useRef(serverToday); // 콜백·타이머 안에서 최신 값을 읽으려고
  useEffect(() => {
    serverTodayRef.current = serverToday;
  }, [serverToday]);

  // 요일 칸을 누르면 그 날짜로. 오늘이면 date 없이, 뒤로 가기 기록은 쌓지 않음
  // 오늘을 아직 모르면 date를 붙여 부르고, 응답이 is_today면 그때 지움(아래 loadHome)
  const selectDate = (ymd: string) => setParams(ymd === serverToday ? {} : { date: ymd }, { replace: true });

  // 복약 푸시를 눌러 열었을 때의 주소 /?date=…&time=HH:MM의 time. 처음 불러온 뒤 그 칸을 펼치고 한 번만 씁니다 (REQ-NOTI-002)
  const pushTime = useRef(params.get("time"));

  // 마지막 홈 요청 번호. 요일 칸을 빠르게 바꾸면 요청이 겹치는데, 늦게 온 이전 날짜 응답이 화면(과 저장할 기록)을 덮지 않게 버림
  const requestSeq = useRef(0);
  const summarySeq = useRef(0);
  // 오늘 응답을 받고 주소의 date만 지울 때, 주소가 바뀌어 같은 오늘을 한 번 더 부르지 않게
  const skipNextLoad = useRef(false);
  // 마지막으로 홈을 부른 시각. 날짜 바뀜 확인(아래)을 불러온 직후에 또 하지 않게
  const lastLoadAt = useRef(0);

  // 홈 불러오기 + 지금 칸을 첫 안 먹은 칸으로. 처음 열 때, 날짜를 바꿀 때, 끼니를 고른 뒤(칸 수가 바뀔 수 있음) 부릅니다
  const loadHome = useCallback(() => {
    if (skipNextLoad.current && !date) {
      skipNextLoad.current = false;
      return;
    }
    const seq = ++requestSeq.current;
    lastLoadAt.current = Date.now();
    getHome(date)
      .then((h) => {
        if (seq !== requestSeq.current) return;
        if (h.is_today) {
          setServerToday(h.date);
          if (date) {
            skipNextLoad.current = true; // 받은 오늘 응답을 그대로 쓰고 주소의 date만 지움
            setParams({}, { replace: true });
          }
        } else if (serverTodayRef.current === null) {
          // 지난 날짜로 바로 열면(화단에서 들어옴, 새로고침) 오늘을 모르므로 date 없이 한 번 물어봄. 오늘 이후 칸을 막는 데 씀
          getHome()
            .then((t) => setServerToday(t.date))
            .catch(() => {});
        }
        setError(null);
        setLoadedAt(Date.now());
        setHome(h);
        setBloomPhase("idle");
        setRotate("nearest");
        const first = h.slots.findIndex((s) => !slotDoneOf(s));
        // 푸시로 들어왔으면 알림이 가리킨 칸을, 맞는 칸이 없으면 첫 안 먹은 칸을 엶
        const pushed = pickSlotIndex(h.slots, pushTime.current);
        setCurrent(pushed ?? (first < 0 ? h.slots.length : first));
        if (pushTime.current !== null) {
          pushTime.current = null;
          // date가 있을 때는 위에서(오늘이면) 주소를 이미 비웠고, 아니면 주소를 그대로 둡니다(새로고침해도 같은 칸이 열릴 뿐).
          // date가 없을 때만 time을 지우는데, 주소가 바뀌면 loadHome이 다시 돌아 칸을 덮어쓰므로 한 번 건너뜀
          if (!date) {
            skipNextLoad.current = true;
            setParams({}, { replace: true });
          }
        }
      })
      .catch((err) => {
        if (seq !== requestSeq.current) return;
        // 주소의 날짜가 조회 범위(오늘−6일 ~ 오늘) 밖이거나 형식이 틀리면 422 → 오늘로 다시 엶
        if (date && err instanceof ApiError && err.status === 422) setParams({}, { replace: true });
        else setError("홈 정보를 불러오지 못했어요. 잠시 후 다시 시도해 주세요");
      });
  }, [date, setParams]);

  // 헤더 오른쪽 `포인트 N P` (명세 7-H, REQ-MED-022)
  const pointBalance = home?.point_balance;
  useEffect(() => {
    if (pointBalance !== undefined) setHeaderPoints(pointBalance);
  }, [pointBalance]);

  useEffect(() => {
    loadHome();
    const timer = advanceTimer; // 정리할 때의 최신 타이머를 지우려고 .current가 아니라 ref 객체를 받아 둠
    return () => window.clearTimeout(timer.current);
  }, [loadHome]);

  // 화면을 켜 둔 채 서버의 '오늘'이 바뀌면 다시 불러오기 (와이어프레임 A-2)
  // 하루가 바뀌는 시각은 서버가 정해서(4-10) 기기 시계로는 알 수 없습니다. date 없이 홈을 불러 날짜만 비교합니다.
  // 화면으로 돌아올 때 + 켜 둔 동안 5분마다, 요청은 1분에 한 번까지. 저장 중이면 다음 확인 때
  const busyRef = useRef(busy);
  useEffect(() => {
    busyRef.current = busy;
  }, [busy]);
  useEffect(() => {
    const checkDayChange = () => {
      if (document.visibilityState !== "visible" || busyRef.current) return;
      if (Date.now() - lastLoadAt.current < 60_000) return;
      lastLoadAt.current = Date.now();
      getHome()
        .then((t) => {
          if (t.date === serverTodayRef.current) return;
          const known = serverTodayRef.current !== null;
          setServerToday(t.date);
          if (known) loadHome(); // 보던 날짜를 다시 부름. 조회 범위를 벗어났으면 422 처리로 오늘이 열림
        })
        .catch(() => {}); // 확인 실패는 다음 확인 때 다시
    };
    const interval = window.setInterval(checkDayChange, 5 * 60_000);
    document.addEventListener("visibilitychange", checkDayChange);
    window.addEventListener("focus", checkDayChange);
    return () => {
      window.clearInterval(interval);
      document.removeEventListener("visibilitychange", checkDayChange);
      window.removeEventListener("focus", checkDayChange);
    };
  }, [loadHome]);

  const slots = useMemo(() => home?.slots ?? [], [home]); // ?? []가 렌더마다 새 배열을 만들어 아래 useMemo가 매번 다시 도는 것 방지
  const DONE = slots.length; // 빈 판 자리
  const slotDone = useMemo(() => slots.map(slotDoneOf), [slots]);
  const repeatedLabels = new Set<string>();
  const seenLabels = new Set<string>();
  for (const { slot_label: label } of slots) {
    if (!label) continue;
    if (seenLabels.has(label)) repeatedLabels.add(label);
    seenLabels.add(label);
  }
  const doneCount = slotDone.filter(Boolean).length;
  const allDone = slots.length > 0 && doneCount === slots.length;
  const editable = home?.is_editable ?? false;

  const goTo = useCallback((k: number) => {
    setRotate("nearest");
    setCurrent(k);
  }, []);

  // 회차 이동과 복용 후 자동 전환이 같은 선택 상태를 사용합니다.
  const sliding = slots.length > 4;
  const firstVisible = sliding ? Math.max(0, Math.min(current - 1, slots.length - 3)) : 0;
  const canPrev = !busy && current > 0;
  const canNext = !busy && current < slots.length - 1;
  const slotSwipe = useSwipe({
    onSwipeLeft: () => canNext && goTo(current + 1),
    onSwipeRight: () => canPrev && goTo(current - 1),
  });

  // 칸을 다 먹은 뒤: 다음 안 먹은 칸(없으면 빈 판)으로 한 방향 회전
  const advanceFrom = useCallback((from: number, doneNow: boolean[]) => {
    setSavePhase("advancing");
    window.clearTimeout(advanceTimer.current);
    advanceTimer.current = window.setTimeout(() => {
      const n = doneNow.length;
      let next = n;
      for (let i = 1; i <= n; i++) {
        const k = (from + i) % n;
        if (!doneNow[k]) { next = k; break; }
      }
      setRotate("advance");
      setCurrent(next);
      setSavePhase("idle"); // 회전이 끝나야 잠금을 풉니다(toggleSlot·toggleItem)
    }, 650);
  }, []);

  // 화면 데이터에서 기록 상태만 바꾸기 (응답 전에 먼저 보여 줄 때, 실패해서 되돌릴 때)
  const applyStatus = (ids: number[], status: "taken" | "pending") =>
    setHome((h) =>
      h && {
        ...h,
        slots: h.slots.map((s) => ({
          ...s,
          items: s.items.map((i) =>
            ids.includes(i.intake_id) ? { ...i, status, taken_at: status === "taken" ? new Date().toISOString() : null } : i,
          ),
        })),
      },
    );

  // PATCH 응답 반영: 기록마다 상태·먹은 시각, 마지막 응답의 day_summary·flower로 그날 개수·꽃(요일 미니 약통 포함)
  const applyResults = (results: IntakePatchResponse[]) => {
    const last = results.at(-1);
    if (!last) return;
    const byId = new Map(results.map((r) => [r.intake_id, r]));
    const { day_summary: summary, flower } = last;
    setHome(
      (h) =>
        h && {
          ...h,
          day_summary: summary,
          flower: { bloomed: flower.bloomed, flower_code: flower.bloomed ? h.flower.flower_code : null },
          week: h.week.map((w) =>
            w.date === summary.log_date
              ? { ...w, done_count: summary.done_count, total_count: summary.total_count, bloomed: flower.bloomed }
              : w,
          ),
          slots: h.slots.map((s) => ({
            ...s,
            items: s.items.map((i) => {
              const r = byId.get(i.intake_id);
              return r ? { ...i, status: r.status, taken_at: r.taken_at } : i;
            }),
          })),
        },
    );
    // PATCH에는 꽃 종류가 없어 홈 재조회가 끝날 때까지 약통만 새싹으로 둔다.
    const justBloomed = flower.bloomed && results.some((r) => r.flower.just_bloomed);
    if (justBloomed) setBloomPhase("waiting");
    else if (!flower.bloomed) setBloomPhase("idle");
    // 처음부터 완료였던 칸을 취소하면 PATCH만으로는 예정/시간 지남을 구분할 수 없다.
    const reopened = slots.some((slot) =>
      slot.slot_status === "done" && slot.items.some((item) => byId.has(item.intake_id)),
    );
    if (home && (justBloomed || reopened || flower.bloomed !== home.flower.bloomed)) refreshHomeSummary();
  };

  // 체크 결과와 선택한 회차는 유지하고 서버가 계산하는 값만 갱신한다.
  const refreshHomeSummary = () => {
    const seq = requestSeq.current;
    const summary = ++summarySeq.current;
    const isCurrent = () => seq === requestSeq.current && summary === summarySeq.current;
    const startBloom = () => setBloomPhase((phase) => phase === "waiting" ? "animating" : phase);
    getHome(date)
      .then((h) => {
        if (!isCurrent()) return;
        if (h.date !== home?.date) return startBloom();
        const statuses = new Map(h.slots.map((slot) => [slot.items[0].intake_id, slot.slot_status]));
        setLoadedAt(Date.now());
        setHome((cur) => cur && {
          ...cur,
          flower: { ...cur.flower, flower_code: h.flower.flower_code },
          point_balance: h.point_balance,
          slots: cur.slots.map((slot) => {
            const status = statuses.get(slot.items[0].intake_id);
            return status && status !== "done" ? { ...slot, slot_status: status } : slot;
          }),
        });
        startBloom();
      })
      .catch(() => {
        if (isCurrent()) startBloom(); // 꽃 종류를 못 받으면 기본 데이지로 개화
      });
  };

  // 저장 실패: 서버 문구를 띄우고, 중간까지 저장됐을 수 있어 서버 값으로 다시 맞춤(없는 기록 404도 목록 새로고침, 명세 4장)
  const onSaveError = (err: unknown) => {
    alert(err instanceof ApiError ? err.message : "저장하지 못했어요. 다시 눌러 주세요");
    const seq = ++requestSeq.current;
    getHome(date)
      .then((h) => {
        if (seq !== requestSeq.current) return;
        setLoadedAt(Date.now());
        setHome(h);
        setBloomPhase("idle");
      })
      .catch(() => {});
  };

  // 목록에서 약 하나 체크·취소
  const toggleItem = async (k: number, intakeId: number) => {
    if (!home || !editable || busy) return;
    const item = slots[k].items.find((i) => i.intake_id === intakeId)!;
    const next = item.status === "taken" ? "pending" : "taken";
    const wasDone = slotDone[k];
    if (k !== current) goTo(k);
    setSavePhase("saving");
    applyStatus([intakeId], next); // 먼저 화면을 바꾸고
    try {
      applyResults([await patchIntake(intakeId, next)]);
      const nowDone = slots[k].items.every((i) => (i.intake_id === intakeId ? next === "taken" : i.status === "taken"));
      if (!wasDone && nowDone) return advanceFrom(k, slotDone.map((d, i) => (i === k ? true : d)));
    } catch (err) {
      applyStatus([intakeId], item.status === "taken" ? "taken" : "pending"); // 실패하면 되돌리기
      onSaveError(err);
    }
    setSavePhase("idle");
  };

  // [먹었어요] / [체크 취소]: 칸 안 약 전체. 동시에 보내면 꽃 판단이 어긋날 수 있어 하나씩 순서대로
  // 중간에 실패하면 거기서 멈추고, 이미 성공한 기록은 그대로 둔 채 서버 값으로 다시 맞춤. 다시 누르면 남은 약만 보냄
  // 다음 칸으로 회전하는 동안(650ms)도 잠가 둡니다. 풀어 두면 더블클릭의 두 번째 클릭이 [체크 취소]를 눌러 방금 체크를 되돌립니다.
  const toggleSlot = async () => {
    if (current === DONE || !editable || busy) return;
    const s = slots[current];
    const done = slotDone[current];
    const ids = s.items.filter((i) => (done ? i.status === "taken" : i.status !== "taken")).map((i) => i.intake_id);
    setSavePhase("saving");
    const { results, error } = await patchIntakesInOrder(ids, done ? "pending" : "taken");
    applyResults(results);
    if (error) onSaveError(error);
    else if (!done) return advanceFrom(current, slotDone.map((d, i) => (i === current ? true : d)));
    setSavePhase("idle");
  };

  if (error) return <LoadStatus error={error} onRetry={() => {
    setError(null);
    setHome(null);
    loadHome();
  }} />;
  if (!home) return <LoadStatus />;

  const d = new Date(`${home.date}T00:00:00+09:00`);
  const today = home.is_today ? home.date : serverToday; // 오늘 이후 칸 판단. null = 아직 모름
  const dateLabel = (
    <p className="text-olive-ink">
      {d.getMonth() + 1}월 {d.getDate()}일 {WEEKDAYS[d.getDay()]}요일
    </p>
  );
  // 요일 미니 약통: 이번 주 일~토, 오늘 이후 칸은 흐리게·누를 수 없음 (명세 5장 `week`)
  const weekRow = (
    <div className="home-week mt-2 flex">
      {home.week.map((w) => {
        const wd = new Date(`${w.date}T00:00:00+09:00`);
        const selected = w.date === home.date;
        const progress = w.total_count ? w.done_count / w.total_count : 0;
        // 오늘을 모르는 동안(지난 날짜로 열고 오늘을 물어본 응답 전, 보통 1초 안)은 보고 있는 날짜 이후 칸을 잠시 막음
        const future = today === null ? w.date > home.date : w.date > today;
        return (
          <button
            key={w.date}
            type="button"
            onClick={() => selectDate(w.date)}
            disabled={busy || future}
            aria-label={`${w.date === today ? "오늘, " : ""}${wd.getMonth() + 1}월 ${wd.getDate()}일 ${WEEKDAYS[wd.getDay()]}요일 약통 보기, ${w.total_count}개 중 ${w.done_count}개 완료${future ? " (아직 오지 않은 날)" : ""}`}
            aria-pressed={selected}
            // 7칸이 한 줄이라 높이만 48px, 너비는 칸에 맞춤 (docs/fe-code-convention.md 5장 예외)
            className="group flex min-h-12 flex-1 justify-center disabled:opacity-60"
          >
            <span className="flex flex-col items-center gap-1 text-sm font-semibold text-olive-ink">
              {WEEKDAYS[wd.getDay()]}
              <span
                className="home-day grid size-9 place-items-center rounded-full text-[17px] font-bold text-ink group-aria-pressed:transform-[scale(1.15)]"
                style={{ background: `conic-gradient(var(--color-${selected ? "sun" : "olive"}) ${progress * 100}%, var(--color-olive-line) 0)` }}
              >
                <span className="grid size-[30px] place-items-center rounded-full bg-white">
                  <span className="leading-none tabular-nums [text-box:trim-both_cap_alphabetic]">{wd.getDate()}</span>
                </span>
              </span>
              <svg aria-hidden="true" viewBox="0 0 6 6" className="mt-0.5 size-[6px] shrink-0 fill-sun-ink">
                {w.date === today && <circle cx="3" cy="3" r="3" />}
              </svg>
            </span>
          </button>
        );
      })}
    </div>
  );

  // 명세 5장: 빈 상태는 오늘을 볼 때 복용 중인 처방이 없으면. 처방은 있는데 그날 칸이 없으면(시작 전, 필요시 약만 등) 빈 약통
  // 지난 날짜는 처방이 끝났어도 약통을 보여 줌(화단에서 들어와 고칠 수 있게, REQ-MED-019)
  if (home.is_today && !home.has_active_prescription) {
    return (
      <div {...swipe}>
        <HomeGardenNav current="home" />
        {/* 이번 주에 먹던 약이 끝났으면 요일 줄로 지난 날을 열어 고칠 수 있게 함. 이번 주 기록이 없으면(처음 가입 등) 숨김 */}
        {home.week.some((w) => w.total_count > 0) && (
          <section className="px-4">
            {dateLabel}
            {weekRow}
          </section>
        )}
        <div className="px-4 py-6 text-center">
          <p className="text-lg">처방전을 찍어 약을 등록해 보세요</p>
          <Link to="/register" className="tap mt-6 inline-flex items-center rounded-2xl bg-olive px-6 py-2 text-lg font-bold text-white">
            처방 등록하기
          </Link>
        </div>
      </div>
    );
  }

  const noSlots = slots.length === 0;
  const needsSchedule = home.schedule_check_items.length > 0;
  const hasAsNeeded = home.as_needed_items.length > 0;
  const onlyCalendar = noSlots && !needsSchedule && !hasAsNeeded;
  const visibleSlots = sliding ? 3 : slots.length;
  const cur = current === DONE ? null : slots[current];
  const condition = cur?.items[0]?.condition_label?.trim();
  const meal = cur?.slot_label?.match(/^(아침|점심|저녁)\s+/)?.[0];
  const badge = meal && condition?.startsWith(meal) ? condition.slice(meal.length) : condition;
  const curDone = current !== DONE && slotDone[current];
  const remaining = cur?.items.filter((item) => item.status !== "taken").length ?? 0;
  const drugSummary = cur && (cur.items.length >= 4
    ? `${cur.items[0].drug_name} 외 ${cur.items.length - 1}개`
    : cur.items.map((item) => `${item.drug_name} ${item.dose_text}`).join(", "));
  const actionLabel = savePhase === "saving" ? "저장 중…"
    : savePhase === "advancing" ? "복용 완료"
    : curDone ? "체크 취소"
    : `남은 약 ${remaining}개 먹었어요`;
  const isLate = cur?.slot_status === "late" && !curDone;
  const dayWord = home.is_today ? "오늘" : "이날"; // 지난 날짜를 볼 때는 '오늘' 대신

  return (
    <div className="pb-6" {...swipe}>
      <div className={onlyCalendar ? "mx-auto max-w-[640px] lg:px-6" : "lg:grid lg:grid-cols-2 lg:items-start lg:gap-4 lg:px-6"}>
      <div className="min-w-0 self-stretch">
      {home.generating_guides.length > 0 && (
        <Link to={`/guides/${home.generating_guides[0].prescription_id}`} className="tap mx-4 mb-4 flex items-center gap-3 rounded-[22px] bg-white px-4 py-3 shadow-card lg:mx-0">
          <svg aria-hidden="true" viewBox="208 75 400 555" className="h-12 w-10 shrink-0">
            <image href={fairyFace} width="2172" height="724" />
          </svg>
          <span className="flex-1 break-keep">
            <strong className="block text-[17px] text-olive-ink">새로운 처방을 등록했어요!</strong>
            <span className="text-[15px] text-ink-sub">맞춤 가이드를 만들고 있어요.</span>
          </span>
          <span aria-hidden="true" className="text-2xl text-olive">›</span>
        </Link>
      )}

      <div className={`flow-root bg-olive-soft lg:[@media(min-height:800px)]:sticky lg:top-24 lg:rounded-[32px] lg:pt-[clamp(12px,10svh_-_48px,48px)] ${
        onlyCalendar ? "pb-6" : "lg:pb-[clamp(12px,10svh_-_48px,48px)]"
      }`}>
      <section className="px-4 text-ink lg:px-[7%]">
        <div className={!noSlots && !allDone ? "short-screen:flex short-screen:flex-wrap short-screen:items-center short-screen:justify-between short-screen:gap-x-2" : ""}>
          <div className="flex items-center justify-between gap-3 text-[17px] font-bold">
            {dateLabel}
            <Link
              to="/garden"
              aria-disabled={busy}
              onClick={(e) => busy && e.preventDefault()}
              className="tap flex items-center gap-2 text-olive-ink lg:hidden"
            >
              내 화단 <span aria-hidden="true">›</span>
            </Link>
          </div>
          <h2 className="text-[28px] font-black leading-tight max-[359px]:text-2xl lg:mt-3 short-screen:text-lg short-screen:lg:mt-0">
            {noSlots ? (
              <span className="break-keep">{needsSchedule ? "복용 시간을 확인해 주세요" : `${dayWord}은 예정된 복약이 없어요`}</span>
            ) : allDone ? (
              <span className="text-olive">{dayWord} 약을 다 먹었어요</span>
            ) : (
              <>
                복약 <span className="text-olive">{doneCount}/{slots.length}회</span> 완료
              </>
            )}
          </h2>
        </div>
        {weekRow}
      </section>

      {onlyCalendar ? (
        <Link to="/meds" className="tap mx-6 mt-6 flex min-h-20 items-center gap-2 rounded-full bg-white px-6 py-4 font-bold text-olive-ink">
          <IntakeIcon taken className="size-7" />
          <span className="flex-1 break-keep">내 약에서 복용 일정 확인하기</span>
          <span aria-hidden="true" className="text-2xl">›</span>
        </Link>
      ) : noSlots ? (
        <section className="mx-4 mt-5 flex items-center gap-3 rounded-[22px] bg-white p-4 max-lg:mb-5">
          <p className="break-keep text-ink-sub">
            {needsSchedule
              ? "‘복용 시간 확인이 필요해요’에서 약별 안내를 확인해 주세요."
              : "필요할 때 먹는 약은 ‘필요할 때 복용’에서 확인해 주세요."}
          </p>
        </section>
      ) : (
      // 작은 화면에서도 회차를 볼 수 있도록 약통 너비에 높이 기준 상한을 둔다.
      <div className="relative isolate max-lg:flex max-lg:justify-center max-lg:overflow-clip before:absolute before:inset-x-0 before:bottom-0 before:-z-10 before:h-[42%] before:rounded-t-[32px] before:bg-cream lg:before:hidden">
      <div className="home-pillbox">
        <PillBox3D
          key={slotDone.length}
          slotDone={slotDone}
          current={current}
          rotate={rotate}
          bloomed={home.flower.bloomed && bloomPhase !== "waiting"}
          animateBloom={bloomPhase === "animating"}
          flowerCode={home.flower.flower_code}
          label={allDone ? `${dayWord} 약을 다 먹은 약통` : `${cur ? slotName(cur) : ""} 칸이 열린 약통`}
        />
      </div>

      </div>
      )}
      </div>

      </div>
      <div>
      {!noSlots && (
        <h2 className="mt-px mr-4 mb-[14px] ml-7 hidden text-[26px] leading-[1.2] font-black lg:block">{dayWord}의 복약</h2>
      )}
      {/* 복용 시간 확인이 필요한 약 (오늘만, 명세 5장, 와이어프레임 A-2)
          끼니만 모름(meal_unknown): 카드 안에서 회차마다 끼니를 골라 저장 → 홈을 다시 불러와 약통 칸에 들어감
          복용법 자체를 모름(timing_unknown): 약 상세(C-2)로 이동해 거기서 고름
          일과에서 그 끼니를 안 먹음(meal_skipped, 2차): 같은 카드에서 그 회차만 안내 문구(골라도 안 풀림, 명세 4-10) */}
      {needsSchedule && (
        <>
          <h3 className="mx-4 mt-6 mb-2 text-lg font-bold">복용 시간 확인이 필요해요</h3>
          {home.schedule_check_items.map((it) =>
            (it.reason === "meal_unknown" || it.reason === "meal_skipped") && it.conditions?.length ? (
              <div key={it.prescription_item_id} className="mx-4 mb-2 rounded-2xl bg-whitegold-light px-4 py-4">
                <b>{it.drug_name}</b> <small className="text-ink-sub">{it.dose_text}</small>
                <span className="block text-[14px] text-sun-ink">{it.condition_summary}</span>
                {it.conditions.map((c) => (
                  <div key={c.condition_id} className="mt-2">
                    {/* 회차가 하나면 'n회차' 줄 없이 칩만 */}
                    <DoseConditionPicker
                      conditionId={c.condition_id}
                      reason={c.reason}
                      label={it.conditions!.length > 1 ? `${c.dose_no}회차` : undefined}
                      onSaved={loadHome} // recalculate_schedule()이 시간표·오늘 안 먹은 칸을 바꾸므로 GET /home 다시
                    />
                  </div>
                ))}
              </div>
            ) : (
            <Link
              key={it.prescription_item_id}
              to={`/meds/items/${it.prescription_item_id}`}
              className="mx-4 mb-2 flex items-center justify-between rounded-2xl bg-whitegold-light px-4 py-4"
            >
              <span>
                <b>{it.drug_name}</b> <small className="text-ink-sub">{it.dose_text}</small>
                <span className="block text-[14px] text-sun-ink">{it.condition_summary}</span>
              </span>
              <span className="text-ink-sub">›</span>
            </Link>
            ),
          )}
        </>
      )}

      {!noSlots && (
      <>
      <section className="mx-4 rounded-3xl bg-white px-5 pb-5 lg:rounded-2xl max-[389px]:px-3 shadow-card">
      <div
        className={`border-b border-line py-3 ${sliding ? "-mx-3 flex touch-pan-y touch-pinch-zoom items-center" : ""}`}
        onTouchStart={sliding ? (event) => {
          // 회차 탭을 밀 때 홈 → 화단 스와이프는 시작하지 않습니다.
          event.stopPropagation();
          slotSwipe.onTouchStart(event);
        } : undefined}
        onTouchEnd={sliding ? slotSwipe.onTouchEnd : undefined}
        onTouchCancel={sliding ? slotSwipe.onTouchCancel : undefined}
      >
        {sliding && (
          <button type="button" aria-label="이전 복약 시간" className="tap text-2xl text-olive disabled:opacity-30" disabled={!canPrev} onClick={() => goTo(current - 1)}>‹</button>
        )}
        <div className={sliding ? "min-w-0 flex-1 overflow-hidden" : ""}>
          <div
            className="home-slot-track relative flex"
            style={{ transform: `translateX(${-firstVisible * 100 / visibleSlots}%)` }}
          >
            {cur && (
              <span
                aria-hidden="true"
                className="home-slot-selection absolute inset-y-0 left-0 rounded-2xl bg-olive"
                style={{ width: `${100 / visibleSlots}%`, transform: `translateX(${current * 100}%)` }}
              />
            )}
              {slots.map((s, k) => (
                <button
                  key={`${s.scheduled_time}-${k}`} // 식전·식후 칸은 시각이 같을 수 있음
                  onClick={() => goTo(k)}
                  disabled={busy}
                  inert={sliding && (k < firstVisible || k >= firstVisible + 3)}
                  aria-pressed={k === current}
                  style={{ width: `${100 / visibleSlots}%` }}
                  className={`tap relative flex shrink-0 flex-col items-center justify-center rounded-2xl py-1 text-[15px] font-bold leading-5 tracking-tight break-keep ${k === current ? "text-white" : "text-ink"}`}
                >
                  {slotName(s)}
                  <span className="flex flex-wrap items-center justify-center gap-x-1 text-sm">
                    {s.slot_label && (repeatedLabels.has(s.slot_label) || (!slotDone[k] && s.slot_status !== "late")) && (
                      <span className={`tabular-nums ${k === current ? "text-white" : "text-ink-sub"}`}>{s.scheduled_time}</span>
                    )}
                    {slotDone[k] ? (
                      <span className={`flex items-center gap-1 ${k === current ? "text-white" : "text-olive"}`}><DoneCheck />완료</span>
                    ) : s.slot_status === "late" && (
                      <span className={k === current ? "text-white" : "text-sun-ink"}>시간 지남</span>
                    )}
                  </span>
                </button>
              ))}
          </div>
        </div>
        {sliding && (
          <button type="button" aria-label="다음 복약 시간" className="tap text-2xl text-olive disabled:opacity-30" disabled={!canNext} onClick={() => goTo(current + 1)}>›</button>
        )}
      </div>

      {/* 지금 칸 카드 */}
      <div className="pt-4 short-screen:pt-2">
        {cur ? (
          <>
            <p className="text-[22px] font-black leading-7">
              {cur.slot_label} <span className="text-[21px] font-bold text-ink-sub">{cur.scheduled_time}</span>
              {isLate && <span className="float-right rounded-full bg-whitegold-light px-3 py-1 text-sm font-bold text-sun-ink">시간 지남</span>}
            </p>
            {badge && condition !== cur.slot_label && (
              <p className="mt-2 w-fit rounded-full bg-leaf-soft px-3 py-1 text-[15px] font-semibold text-olive-ink">{badge}</p>
            )}
            <p className="mt-2 text-base wrap-anywhere text-ink-sub">{drugSummary}</p>
            <div className="mt-1 mb-4 flex flex-wrap items-baseline justify-between gap-x-2">
              <p className="text-[17px] font-bold">약 {cur.items.length}개 중 {cur.items.length - remaining}개 완료</p>
              {home.is_today && !allDone && <NextDose slots={slots} loadedAt={loadedAt} />}
            </div>
            {editable && (
              <button
                onClick={toggleSlot}
                disabled={busy}
                className={`tap w-full min-h-16 rounded-2xl px-5 py-4 text-xl font-extrabold short-screen:min-h-14 short-screen:py-3 ${curDone ? "bg-surface-muted text-ink" : "bg-olive text-white"}`}
              >
                {actionLabel}
              </button>
            )}
            {editable && isLate && (
              <p className="mt-2 text-center text-base break-keep text-ink-sub">다음 회차에는 평소 양만 드세요</p>
            )}
          </>
        ) : (
          <>
            <p className="text-[22px] font-black leading-7">{allDone ? `${dayWord} 복용 완료` : "남은 약이 있어요"}</p>
            {allDone && <p className="mt-2 text-[17px] font-semibold text-ink-sub">{home.is_today ? "꽃이 피었어요. 내일도 함께해요." : "꽃이 피었어요."}</p>}
          </>
        )}
      </div>
      </section>

      {/* 고른 회차의 약 목록 (빈 판일 때는 전체) */}
      <h3 className="mx-4 mt-6 mb-2 text-xl font-extrabold lg:mt-4 lg:ml-7">{cur ? `${slotName(cur)} 약` : `${dayWord} 먹은 약`}</h3>
      {slots.map((s, k) => {
        if (cur && k !== current) return null;
        const n = s.items.filter((i) => i.status === "taken").length;
        return (
          <section key={`${s.scheduled_time}-${k}`} className="mx-4 mb-2 rounded-2xl bg-white p-4 shadow-card">
            <p className="mb-2 flex items-baseline gap-2 text-base font-semibold text-ink-sub">
              <b className="text-[17px] text-ink">{slotName(s)}</b> {s.slot_label && s.scheduled_time}
              <span className={`ml-auto text-sm font-bold ${n === s.items.length ? "text-olive-ink" : "text-sun-ink"}`}>
                {n}/{s.items.length}개 완료
              </span>
            </p>
            {s.items.map((it) => {
              const on = it.status === "taken";
              // 시각 수정은 오늘 칸이고 아직 안 먹은 약만 (와이어프레임 A-2). 버튼 안에 버튼을 둘 수 없어 줄 옆에 따로 둠
              const canEditTime = home.is_today && !on && it.schedule_id !== null;
              return (
                <div key={it.intake_id} className="mt-2 flex items-center gap-2">
                <button
                  onClick={() => toggleItem(k, it.intake_id)}
                  disabled={!editable || busy}
                  aria-pressed={on}
                  className={`tap flex min-h-14 min-w-0 flex-1 items-center gap-2 rounded-xl px-3 py-2 text-left font-semibold lg:text-[17px] ${on ? "bg-leaf-soft" : "bg-cream"}`}
                >
                  <IntakeIcon taken={on} className="size-7" />
                  <span className="min-w-0 flex-1 wrap-anywhere">
                    {it.drug_name}
                    <small className="ml-2 whitespace-nowrap text-[15px] font-medium text-ink-sub">{it.dose_text}</small>
                  </span>
                  <span
                    className={`flex size-[30px] shrink-0 items-center justify-center rounded-full border-2 text-white ${
                      on ? "border-olive bg-olive" : "border-olive/35"
                    }`}
                    aria-label={on ? "먹음" : "안 먹음"}
                  >
                    <DoneCheck checked={on} />
                  </span>
                </button>
                {canEditTime ? (
                  <button
                    type="button"
                    aria-label={`${it.drug_name} ${s.scheduled_time} 시각 수정`}
                    disabled={busy}
                    className="tap w-20 flex-none rounded-xl border-[1.5px] border-line text-[14px]"
                    onClick={() =>
                      setTimeEdit({ scheduleId: it.schedule_id!, label: `${it.drug_name} · ${it.condition_label}`, time: s.scheduled_time, isAdjusted: it.is_adjusted })
                    }
                  >
                    시각 수정
                  </button>
                ) : home.is_today && it.schedule_id !== null && (
                  <span className="w-20 flex-none text-center text-sm font-semibold text-olive">복용 완료</span>
                )}
                </div>
              );
            })}
          </section>
        );
      })}
      {/* 시각 수정 (C-2와 같은 화면, 회차 하나). 저장할 때마다 홈을 다시 불러오고, 열린 칸은 저장 결과로 맞춤 */}
      {timeEdit && home.is_today && (
        <section className="mx-4 mb-2">
          <DoseTimeEditor
            key={timeEdit.scheduleId}
            doses={[timeEdit]}
            today={home.date}
            onSaved={(r) => {
              setTimeEdit((t) => t && { ...t, time: r.dose_time ?? t.time, isAdjusted: r.adjusted_time !== null });
              loadHome();
            }}
            onClose={() => setTimeEdit(null)}
          />
        </section>
      )}
      </>
      )}

      {/* 필요할 때 복용 (1차는 목록만, 체크 없음 · 명세 4-9 6) */}
      {home.as_needed_items.length > 0 && (
        <>
          <h3 className="mx-4 mt-6 mb-2 text-lg font-bold">필요할 때 복용</h3>
          <section className="mx-4 rounded-2xl bg-white p-4 shadow-card">
            {home.as_needed_items.map((it) => (
              <p key={it.prescription_item_id} className="flex items-baseline gap-2 py-2">
                <span className="flex-1">
                  {it.drug_name}
                  <small className="ml-2 whitespace-nowrap text-[15px] font-medium text-ink-sub">{it.dose_text}</small>
                </span>
                <span className="text-[14px] text-ink-sub">{it.condition_summary}</span>
              </p>
            ))}
          </section>
        </>
      )}

      {!noSlots && home.uses_default_routine && (
        <Link to="/my/health#routine" className="tap mx-4 mt-6 flex items-center justify-between gap-3 rounded-2xl bg-white p-4 break-keep shadow-card">
          <span>
            <strong className="block">기본 일과를 기준으로 복용 시간을 정했어요.</strong>
            <span className="text-[15px] text-olive-ink">내 생활에 맞게 변경할 수 있어요.</span>
          </span>
          <span aria-hidden="true" className="text-2xl text-olive">›</span>
        </Link>
      )}
      </div>
      </div>
    </div>
  );
}
