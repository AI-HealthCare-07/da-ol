// F-1 이전 대화 목록 + 지우기 확인 팝업 (2차 REQ-CHAT-003, 명세 7-5-1·7-5-3)
import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { ApiError } from "@/shared/api/client";
import { monthDay, todayKST } from "@/shared/lib/date";
import { deleteSession, listSessions, type SessionSummary } from "../api/chat";

interface Props {
  refreshKey?: number;
  currentSessionId: number | null;
  disabled: boolean; // 새 대화방을 만드는 중이면 대화 열기·지우기를 막음
  onOpen: (sessionId: number) => void;
  onDeleted: (sessionId: number) => void;
}

// "2026-12-17T10:05:00+09:00"(서버 KST) → 오늘이면 "오늘 10:05", 아니면 "12월 17일"
function whenLabel(updatedAt: string): string {
  const ymd = updatedAt.slice(0, 10);
  return ymd === todayKST() ? `오늘 ${updatedAt.slice(11, 16)}` : monthDay(ymd);
}

export default function SessionList({ refreshKey, currentSessionId, disabled, onOpen, onDeleted }: Props) {
  const [items, setItems] = useState<SessionSummary[] | null>(null);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [loadError, setLoadError] = useState("");
  const [loadingMore, setLoadingMore] = useState(false);
  const [target, setTarget] = useState<SessionSummary | null>(null); // 지우기 확인 팝업에 띄운 대화
  const [deleting, setDeleting] = useState(false);
  const [notice, setNotice] = useState(""); // 지우기 실패 등 목록 위 안내

  // 첫 쪽을 받아 목록을 바꿉니다(state는 응답이 온 뒤에만 바꿈)
  const fetchFirst = useCallback(() => {
    listSessions(1)
      .then((res) => {
        setItems(res.items);
        setTotal(res.total);
        setPage(1);
      })
      .catch((e: unknown) => setLoadError(e instanceof ApiError ? e.message : "이전 대화를 불러오지 못했어요"));
  }, []);

  useEffect(fetchFirst, [fetchFirst, refreshKey]);

  // [다시 시도]·지우기 404: 불러오는 표시부터 다시
  const reload = () => {
    setLoadError("");
    setItems(null);
    fetchFirst();
  };

  const dialog = useRef<HTMLDialogElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const list = useRef<HTMLElement>(null);
  const deletedIndex = useRef<number | null>(null);
  useLayoutEffect(() => {
    const node = dialog.current;
    if (!node || !target) return;
    node.showModal(); // 첫 버튼인 취소에 초점을 두고 배경 조작을 막습니다.
    return () => node.close();
  }, [target]);

  useLayoutEffect(() => {
    if (target || !list.current) return;
    if (deletedIndex.current === null) {
      trigger.current?.focus();
      trigger.current = null;
      return;
    }
    trigger.current = null;
    const rows = list.current.querySelectorAll<HTMLButtonElement>("li > button:first-child:enabled");
    const next = rows[Math.min(deletedIndex.current, rows.length - 1)];
    (next ?? list.current).focus();
    deletedIndex.current = null;
  }, [target, items]);

  const loadMore = async () => {
    setLoadingMore(true);
    setNotice("");
    try {
      const res = await listSessions(page + 1);
      // 그사이 새 대화가 생겨 밀린 칸이 겹치면 한 번만 보이게
      setItems((prev) => [...(prev ?? []), ...res.items.filter((x) => !prev?.some((p) => p.session_id === x.session_id))]);
      setTotal(res.total);
      setPage(res.page);
    } catch (e: unknown) {
      setNotice(e instanceof ApiError ? e.message : "이전 대화를 더 불러오지 못했어요");
    } finally {
      setLoadingMore(false);
    }
  };

  // 7-5-1은 offset 쪽 나누기라, 지우면 서버의 뒤 칸이 한 칸씩 당겨집니다.
  // 지금까지 본 쪽(1~page)을 다시 받아야 다음 [더 보기]가 대화를 건너뛰지 않습니다(#352 리뷰)
  const refetchSeen = async () => {
    const pages = await Promise.all(Array.from({ length: page }, (_, i) => listSessions(i + 1)));
    const seen = new Set<number>();
    setItems(pages.flatMap((p) => p.items).filter((x) => !seen.has(x.session_id) && seen.add(x.session_id)));
    setTotal(pages[pages.length - 1].total);
  };

  const confirmDelete = async () => {
    if (!target) return;
    setDeleting(true);
    setNotice("");
    try {
      await deleteSession(target.session_id);
      deletedIndex.current = items?.findIndex((s) => s.session_id === target.session_id) ?? 0;
      setItems((prev) => prev?.filter((x) => x.session_id !== target.session_id) ?? null);
      setTotal((t) => t - 1);
      onDeleted(target.session_id);
      // 지운 건 성공. 다시 받기가 실패하면 [더 보기] 때 칸이 어긋날 수 있어 처음부터 다시 받습니다
      await refetchSeen().catch(reload);
    } catch (e: unknown) {
      setNotice(e instanceof ApiError ? e.message : "대화를 지우지 못했어요. 잠시 후 다시 시도해 주세요");
      // 이미 지워진 대화방(다른 기기 등)이면 목록을 새로 받아 맞춥니다 (명세 7-5-3 에러)
      if (e instanceof ApiError && e.code === "NOT_FOUND") reload();
    } finally {
      setDeleting(false);
      setTarget(null);
    }
  };

  if (loadError) {
    return (
      <div className="pt-2">
        <p className="text-error">{loadError}</p>
        <button
          type="button"
          onClick={reload}
          className="tap mt-2 rounded-xl border-[1.5px] border-line bg-white px-4"
        >
          다시 시도
        </button>
      </div>
    );
  }
  if (items === null) return <p className="pt-2 text-ink-sub">이전 대화를 불러오고 있어요...</p>;

  return (
    <section ref={list} tabIndex={-1} aria-label="이전 대화 목록">
      {notice && (
        <p role="alert" className="mb-4 rounded-xl bg-error-soft p-4 text-error">
          {notice}
        </p>
      )}

      {items.length === 0 ? (
        <p className="rounded-2xl bg-leaf-soft p-4 leading-7 break-keep text-ink-sub">아직 이전 대화가 없어요. 궁금한 걸 물어보면 여기에 남아요.</p>
      ) : (
        <ul className="flex flex-col gap-2">
          {items.map((s) => (
            <li key={s.session_id} className={`flex items-stretch gap-2 rounded-2xl shadow-card ${s.session_id === currentSessionId ? "bg-leaf-soft ring-2 ring-olive" : "bg-white lg:bg-cream"}`}>
              <button
                type="button"
                onClick={() => onOpen(s.session_id)}
                disabled={disabled}
                className="tap min-w-0 flex-1 rounded-2xl py-2 pl-4 text-left hover:text-olive disabled:opacity-40"
              >
                <span className="line-clamp-2 font-bold text-balance break-keep [overflow-wrap:anywhere]">{s.title}</span>
                <span className="mt-1 flex flex-wrap gap-x-2 text-base text-ink-sub">
                  <span className="whitespace-nowrap">{whenLabel(s.updated_at)}</span>
                  {s.session_id === currentSessionId && (
                    <span className="font-semibold whitespace-nowrap text-olive-ink">지금 보는 대화</span>
                  )}
                </span>
              </button>
              <button
                type="button"
                onClick={(e) => {
                  trigger.current = e.currentTarget;
                  setTarget(s);
                }}
                disabled={disabled}
                aria-label={`${s.title} 대화 지우기`}
                title="대화 지우기"
                className="tap shrink-0 rounded-2xl px-2 text-base text-ink-sub hover:text-error disabled:opacity-40 lg:mr-1 lg:grid lg:size-12 lg:place-items-center lg:self-center lg:text-error lg:hover:bg-error-soft"
              >
                <span className="lg:hidden">지우기</span>
                <svg aria-hidden="true" className="hidden lg:block" width="26" height="26" viewBox="0 0 26 26" stroke="currentColor">
                  <circle cx="13" cy="13" r="12" className="fill-error-soft" strokeWidth="1.4" />
                  <path d="M7.5 13h11" strokeWidth="2.4" strokeLinecap="round" />
                </svg>
              </button>
            </li>
          ))}
        </ul>
      )}

      {items.length < total && (
        <button
          type="button"
          onClick={() => void loadMore()}
          disabled={loadingMore || deleting}
          className="tap mt-4 w-full rounded-2xl bg-olive-soft font-bold text-olive-ink disabled:opacity-40"
        >
          {loadingMore ? "불러오는 중..." : "더 보기"}
        </button>
      )}

      {target && (
        <dialog
          ref={dialog}
          className="m-auto w-[min(400px,calc(100%-2rem))] rounded-3xl bg-white shadow-card backdrop:bg-ink/40"
          onCancel={(e) => {
            e.preventDefault();
            if (!deleting) setTarget(null);
          }}
          onKeyDown={(e) => {
            if (e.key !== "Tab") return;
            e.preventDefault();
            const buttons = e.currentTarget.querySelectorAll("button");
            buttons[e.target === buttons[0] ? 1 : 0].focus();
          }}
          aria-labelledby="delete-chat-title"
        >
          <div className="p-6">
            <h2 id="delete-chat-title" className="text-xl font-bold text-ink">
              이 대화를 지울까요?
            </h2>
            <p className="mt-2 [overflow-wrap:anywhere] text-base text-ink">{target.title}</p>
            <p className="mt-2 break-keep text-base text-ink-sub">대화를 지우면 다시 볼 수 없어요</p>
            <div className="mt-6 flex gap-2">
              <button
                type="button"
                onClick={() => setTarget(null)}
                disabled={deleting}
                className="tap flex-1 rounded-2xl bg-surface-muted text-base font-bold text-ink"
              >
                취소
              </button>
              <button
                type="button"
                onClick={() => void confirmDelete()}
                disabled={deleting}
                className="tap flex-1 rounded-2xl bg-error text-base font-bold text-white"
              >
                {deleting ? "지우는 중…" : "지우기"}
              </button>
            </div>
          </div>
        </dialog>
      )}
    </section>
  );
}
