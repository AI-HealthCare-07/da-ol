import { DESKTOP_QUERY, useMediaQuery } from "@/shared/lib/useMediaQuery";
import { useCallback, useEffect, useLayoutEffect, useRef, useState, type FormEvent } from "react";
import { useAuth } from "@/app/providers/AuthProvider";
import { ApiError } from "@/shared/api/client";
import { todayKST } from "@/shared/lib/date";
import { createSession, getSessionMessages, getSuggestions, sendMessage, type Suggestion } from "../api/chat";
import { applyEvent, fromHistory, type AssistantMessage, type ChatMessage, type Question } from "../model/message";
import { addVisitQuestion, listVisitQuestions, type VisitQuestion } from "../api/visitQuestions";
import VisitListDialog from "./VisitListDialog";
import VisitSaveDialog from "./VisitSaveDialog";
import AnswerBubble from "./AnswerBubble";
import ChatFairy from "./ChatFairy";
import SessionList from "./SessionList";

// F-1 AI 건강 상담 챗봇 (와이어프레임 F-1. 명세 7-4~6, 2차 이전 대화 7-5-1~3 REQ-CHAT-003)
// 열 때마다 새 대화방을 만듭니다. 위 [이전 대화]로 목록을 열어 지난 대화를 이어 가거나 지울 수 있습니다.

const MAX_LENGTH = 500; // 명세 7-6 content 1~500자
const FAIL_TEXT = "답변을 불러오지 못했어요. 다시 보내기를 눌러 주세요";
const DISCLAIMER = "본 안내는 참고용이며, 의사·약사의 진료와 복약지도를 대체하지 않습니다."; // 가이드와 같은 고정 문구

export default function ChatPage() {
  const { me, startKakao } = useAuth();
  const greeting = me?.nickname ? `안녕하세요, ${me.nickname}님!` : "안녕하세요!";
  const [greetingFont, setGreetingFont] = useState<{ text: string; loaded: boolean }>();
  // 닉네임에 쓰이는 글꼴 조각까지 준비되면 인사말을 보여 줍니다.
  useEffect(() => {
    let active = true;
    const finish = (loaded: boolean) => {
      if (active) setGreetingFont({ text: greeting, loaded });
    };
    void document.fonts.load('26px "Nuka Chat"', greeting)
      .then(() => finish(true), () => finish(false));
    return () => { active = false; };
  }, [greeting]);
  const desktop = useMediaQuery(DESKTOP_QUERY);
  // chat.css에서 창과 대화 영역 사이에 스크롤 대상이 바뀌는 기준입니다.
  const compactLandscape = useMediaQuery("(orientation: landscape) and (max-height: 480px) and (width < 64rem)");
  const [historyVersion, setHistoryVersion] = useState(0);
  const [sessionId, setSessionId] = useState<number | null>(null);
  const [suggestions, setSuggestions] = useState<Suggestion[] | "loading" | "failed">("loading");
  const [error, setError] = useState("");
  const [limit, setLimit] = useState<{ message: string; demoClosed: boolean } | null>(null);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [visit, setVisit] = useState<"list" | { messageId: number; text: string } | null>(null);
  const [savedIds, setSavedIds] = useState<Set<number>>(() => new Set());
  const syncSavedIds = useCallback((items: VisitQuestion[]) => {
    setSavedIds(new Set(items.map((item) => item.chat_message_id).filter((id) => id !== null)));
  }, []);
  const [drafts, setDrafts] = useState<Record<number, string>>({});
  const input = sessionId === null ? "" : drafts[sessionId] ?? "";

  const setDraft = (id: number, value: string) => {
    setDrafts((prev) => {
      const next = { ...prev };
      if (value) next[id] = value;
      else delete next[id];
      return next;
    });
  };
  const [view, setView] = useState<"chat" | "list">("chat");
  const [opening, setOpening] = useState(false); // 이전 대화·새 대화를 불러오는 중
  const [creating, setCreating] = useState(false); // 지운 대화 대신 새 대화방을 만드는 중(목록은 그대로 보임)
  const [banner, setBanner] = useState(""); // 이전 대화를 열지 못했을 때 위 안내
  const nextId = useRef(1);
  const messagesRef = useRef<HTMLDivElement>(null);
  const followAnswer = useRef(true);
  const bottomRef = useRef<HTMLDivElement>(null); // 목록 맨 아래 표시
  const formRef = useRef<HTMLFormElement>(null);
  const emergencyRef = useRef<HTMLDivElement>(null);
  const abortRef = useRef<AbortController | null>(null); // 지금 열린 스트림을 끊는 스위치

  // 답변이 나오는 중인 말풍선이 하나라도 있으면 새 질문을 막습니다 (명세 7-6 ANSWER_IN_PROGRESS)
  const streaming = messages.some((m) => m.role === "assistant" && m.status === "streaming");
  const busy = streaming || opening || creating;

  useEffect(() => {
    if (!limit) return;
    const midnight = Date.parse(`${todayKST()}T00:00:00+09:00`) + 86_400_000;
    const timer = window.setTimeout(() => setLimit(null), midnight - Date.now());
    return () => window.clearTimeout(timer);
  }, [limit]);

  // 한도 안내는 입력창보다 높아 모바일에서 마지막 대화를 가리므로, 실제 높이만큼 대화 아래를 비웁니다(글자 크게 보기 포함).
  useLayoutEffect(() => {
    const form = formRef.current;
    const panel = form?.parentElement;
    if (!limit || !form || !panel) return;
    const syncHeight = () => panel.style.setProperty("--limit-height", `${form.offsetHeight}px`);
    syncHeight();
    const observer = new ResizeObserver(syncHeight);
    observer.observe(form);
    return () => {
      observer.disconnect();
      panel.style.removeProperty("--limit-height");
    };
  }, [limit, view, desktop]); // 모바일 목록을 다녀오거나 PC 폭으로 바뀌면 입력 영역이 새로 그려짐

  // 새 응급 안내가 도착했을 때만 전화 버튼까지 보여 주고 뒤따르는 답변은 스크롤하지 않습니다.
  const last = messages.at(-1);
  const emergencyId = last?.role === "assistant" && last.question && last.emergency ? last.id : null;
  useLayoutEffect(() => {
    if (emergencyId !== null) emergencyRef.current?.scrollIntoView({ block: "end", behavior: "instant" });
  }, [emergencyId, compactLandscape]);

  // 세로 모바일에서는 문서가, PC와 가로 화면에서는 대화 영역이 스크롤됩니다.
  useEffect(() => {
    if (!streaming) return;
    const scroller = desktop || compactLandscape ? messagesRef.current : document.scrollingElement;
    if (!scroller) return;
    const target = scroller === document.scrollingElement ? window : scroller;
    const trackPosition = () => {
      const remaining = scroller.scrollHeight - scroller.clientHeight - scroller.scrollTop;
      followAnswer.current = remaining <= 32; // 모바일 본문 아래 여백 24px 포함
    };
    target.addEventListener("scroll", trackPosition);
    return () => target.removeEventListener("scroll", trackPosition);
  }, [streaming, desktop, compactLandscape]);

  useEffect(() => {
    if (!messages.length || emergencyId !== null || !followAnswer.current) return;
    const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    bottomRef.current?.scrollIntoView({ behavior: streaming || reducedMotion ? "instant" : "smooth", block: "end" });
  }, [messages, streaming, emergencyId, compactLandscape]);

  // 화면을 나가면 열린 스트림을 끊습니다(서버도 LLM 호출을 멈춤, 명세 7-6 비고)
  useEffect(() => () => abortRef.current?.abort(), []);

  useEffect(() => {
    if (error) return;
    let ignore = false;
    createSession()
      .then((session) => {
        if (!ignore) setSessionId(session.session_id);
      })
      .catch(() => {
        if (!ignore) setError("상담을 시작하지 못했어요. 다시 시도해 주세요.");
      });
    return () => {
      ignore = true;
    };
  }, [error]);

  // 추천 질문을 기다리거나 다시 불러오는 동안에도 대화방은 그대로 사용합니다.
  useEffect(() => {
    if (suggestions !== "loading") return;
    let ignore = false;
    getSuggestions()
      .then(({ questions }) => {
        if (!ignore) setSuggestions(questions);
      })
      .catch(() => {
        if (!ignore) setSuggestions("failed");
      });
    return () => {
      ignore = true;
    };
  }, [suggestions]);

  // id번 답변 칸만 change로 바꾸고 나머지는 그대로 둡니다.
  const updateAnswer = (id: number, change: (m: AssistantMessage) => AssistantMessage) => {
    setMessages((prev) => prev.map((m) => (m.id === id && m.role === "assistant" ? change(m) : m)));
  };

  const ask = async (question: Question) => {
    if (sessionId === null || busy || limit) return;
    setBanner("");
    const userId = nextId.current++;
    followAnswer.current = true;
    const answerId = nextId.current++;
    setMessages((prev) => [
      ...prev,
      { id: userId, role: "user", text: question.content },
      {
        id: answerId,
        role: "assistant",
        status: "streaming",
        text: "",
        emergency: null,
        outOfScope: null,
        correction: null,
        sources: [],
        showProfileLink: false,
        errorMessage: "",
        question,
      },
    ]);

    const controller = new AbortController();
    abortRef.current = controller;
    let failText = FAIL_TEXT;

    try {
      await sendMessage(
        sessionId,
        question,
        (e) => {
          if (e.event === "meta") {
            updateAnswer(answerId, (m) => ({ ...m, maskedQuestion: e.data.masked_content }));
            // 서버가 개인정보를 가린 질문으로 내 말풍선을 바꿉니다
            setMessages((prev) => prev.map((m) => (m.id === userId ? { ...m, text: e.data.masked_content } : m)));
            return;
          }
          updateAnswer(answerId, (m) => applyEvent(m, e));
        },
        controller.signal,
      );
    } catch (err) {
      if (controller.signal.aborted) return; // 화면을 나가서 끊은 것
      controller.abort(); // 스트림 도중 오류(JSON 해석 실패 등)면 연결을 닫아 서버도 생성을 멈추게(명세 7-6 비고, 비용)
      if (err instanceof ApiError && err.code === "NOT_FOUND") {
        // 대화방이 없어졌으면 새로 만들고, 다시 보내기로 이어 가게 합니다 (명세 7-6 에러)
        try {
          setSessionId((await createSession()).session_id);
        } catch {
          /* 다시 보내기 때 또 실패하면 같은 안내가 나옴 */
        }
        failText = "대화가 끊겨 새로 시작했어요. 다시 보내기를 눌러 주세요.";
      } else if (err instanceof ApiError && err.code === "ANSWER_IN_PROGRESS") {
        failText = "앞 질문의 답변이 아직 나오고 있어요. 잠시 후 다시 보내 주세요.";
      } else if (err instanceof ApiError && err.code === "VALIDATION_ERROR") {
        failText = "질문은 500자까지 입력할 수 있어요.";
      } else if (err instanceof ApiError && (err.code === "RATE_LIMITED" || err.code === "DEMO_CLOSED")) {
        // 서버가 받지 않은 질문은 대화 기록에 남기지 않습니다.
        setMessages((prev) => prev.filter((m) => m.id !== userId && m.id !== answerId));
        // 응답을 기다리며 다음 질문을 작성했다면 그 초안을 우선한다.
        setDrafts((prev) => prev[sessionId] ? prev : { ...prev, [sessionId]: question.content });
        setLimit({ message: err.message, demoClosed: err.code === "DEMO_CLOSED" });
        return;
      }
    }
    setHistoryVersion((n) => n + 1);
    // done이나 error 없이 끝났으면(연결 끊김, 서버 오류 등) 실패로 봅니다
    updateAnswer(answerId, (m) => (m.status === "streaming" ? { ...m, status: "failed", errorMessage: failText } : m));
  };

  const retry = (answer: AssistantMessage) => {
    const question = answer.question;
    if (!question || busy || limit) return;
    setMessages((prev) => prev.filter((x, i) => x.id !== answer.id && prev[i + 1]?.id !== answer.id));
    void ask(question);
  };

  const showGreeting = () => {
    setView("chat");
    messagesRef.current?.scrollTo({ top: 0, behavior: "instant" });
    window.scrollTo({ top: 0, behavior: "instant" });
  };

  // [새 대화]: 질문 없는 빈 대화방이면 그대로 쓰고, 아니면 새로 만듭니다(빈 대화방은 목록에 안 나옴, 명세 7-5-1 비고)
  const startNew = async () => {
    setBanner("");
    if (messages.length === 0 && sessionId !== null) {
      setDraft(sessionId, "");
      showGreeting();
      return;
    }
    setOpening(true);
    try {
      const session = await createSession();
      setSessionId(session.session_id);
      setMessages([]);
      showGreeting();
    } catch {
      setBanner("새 대화를 시작하지 못했어요. 다시 시도해 주세요.");
    } finally {
      setOpening(false);
    }
  };

  // 목록에서 고른 대화를 열고, 이어서 질문하면 같은 대화방으로 보냅니다 (명세 7-5-2)
  const openSession = async (id: number) => {
    if (creating) return;
    setBanner("");
    setOpening(true);
    try {
      const res = await getSessionMessages(id);
      if (res.messages.some((row) => row.notice?.type === "diagnosis" || row.notice?.type === "prescription_change")) {
        try {
          // 부가 정보 조회가 늦어져도 대화는 열 수 있게 합니다.
          syncSavedIds(await listVisitQuestions(AbortSignal.timeout(3000)));
        } catch {
          setBanner("진료 준비에 추가한 질문을 확인하지 못했어요. 진료 준비 목록에서 다시 확인해 주세요.");
        }
      }
      followAnswer.current = true;
      setMessages(fromHistory(res.messages, () => nextId.current++));
      setSessionId(res.session_id);
      setView("chat");
    } catch (err) {
      // 모바일 목록은 재진입 시 다시 조회하고, PC의 열린 목록도 갱신한다.
      if (err instanceof ApiError && err.status === 404) setHistoryVersion((n) => n + 1);
      setBanner(err instanceof ApiError ? err.message : "대화를 불러오지 못했어요. 다시 시도해 주세요.");
    } finally {
      setOpening(false);
    }
  };

  // 지금 열린 대화를 지웠으면 빈 새 대화로 바꿉니다
  const onDeleted = (id: number) => {
    setDraft(id, "");
    if (id !== sessionId) return;
    setMessages([]);
    setSessionId(null);
    // 만드는 동안 다른 대화를 열면 늦게 끝난 응답이 sessionId를 덮어써 엉뚱한 대화방으로 질문이 가서 막습니다(#352 리뷰)
    setCreating(true);
    createSession()
      .then((session) => setSessionId(session.session_id))
      .catch(() => setError("상담을 시작하지 못했어요. 다시 시도해 주세요."))
      .finally(() => setCreating(false));
  };

  const onSubmit = (e: FormEvent) => {
    e.preventDefault();
    const content = input.trim();
    if (!content || busy || limit || sessionId === null) return;
    setDraft(sessionId, "");
    void ask({ content, is_recommended_question: false });
  };

  if (error) {
    return (
      <div className="mx-4 mt-4 rounded-2xl bg-error-soft p-4 text-center">
        <p role="alert" className="break-keep text-error">{error}</p>
        <button
          type="button"
          className="tap mt-3 rounded-2xl bg-white px-4 font-bold text-olive-ink shadow-card hover:bg-leaf-soft"
          onClick={() => {
            setView("chat");
            setError("");
          }}
        >
          다시 시도
        </button>
      </div>
    );
  }
  if (sessionId === null && view === "chat") {
    return <p className="px-4 pt-6 text-center text-ink-sub">상담을 준비하고 있어요...</p>;
  }

  // 낮은 화면의 한도 안내 중에는 위쪽 도구를 고정하지 않아 지난 대화를 볼 자리를 남깁니다.
  const toolbar = (
    <div className={`sticky top-14 z-[4] max-[359px]:static -mt-2 mb-2 flex flex-col gap-2 max-lg:bg-cream py-2 lg:static lg:mt-0 lg:shrink-0 lg:flex-row-reverse lg:items-center lg:gap-4 lg:pt-0 ${limit && view === "chat" ? "[@media(max-height:600px)]:static" : ""}`}>
      <div className="flex shrink-0 flex-wrap items-center justify-between gap-1 font-bold text-olive-ink lg:gap-2">
        {desktop ? null : view === "chat" ? (
          <button
            type="button"
            onClick={() => {
              setBanner("");
              setView("list");
            }}
            disabled={busy}
            className="tap rounded-2xl bg-white px-2 max-[359px]:px-1 shadow-card hover:bg-leaf-soft disabled:opacity-50"
          >
            <span className="max-[359px]:hidden">☰ </span>이전 대화
          </button>
        ) : (
          <button
            type="button"
            onClick={() => {
              setBanner("");
              setView("chat");
            }}
            disabled={busy || sessionId === null}
            className="tap rounded-2xl bg-white px-2 max-[359px]:px-1 shadow-card hover:bg-leaf-soft disabled:opacity-50"
          >
            ‹ 대화로 돌아가기
          </button>
        )}
        {(desktop || view === "chat") && (
          <button
            type="button"
            onClick={() => setVisit("list")}
            disabled={busy}
            className="tap rounded-2xl bg-white px-2 max-[359px]:px-1 shadow-card hover:bg-leaf-soft disabled:opacity-50 lg:px-4"
          >
            진료 준비
          </button>
        )}
        <button
          type="button"
          onClick={() => void startNew()}
          disabled={busy}
          className="tap rounded-2xl bg-olive-soft px-2 max-[359px]:px-1 hover:bg-olive hover:text-white disabled:opacity-50 lg:px-4"
        >
          <span className="max-[359px]:hidden">+ </span>새 대화
        </button>
      </div>
      {(desktop || view === "chat") && (
        <p className="flex-1 rounded-2xl px-4 py-2 leading-6 text-pretty break-keep text-ink-sub max-lg:bg-surface-muted lg:flex lg:min-h-12 lg:items-center lg:gap-2 lg:px-1 lg:text-olive-ink">
          <svg aria-hidden="true" className="hidden shrink-0 lg:block" width="20" height="20" viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth="1.6">
            <circle cx="10" cy="10" r="8" />
            <path d="M10 9v5" strokeLinecap="round" />
            <circle cx="10" cy="6" r=".95" fill="currentColor" stroke="none" />
          </svg>
          <span>{DISCLAIMER}</span>
        </p>
      )}
    </div>
  );
  const bannerView = banner && (
    <p role="alert" className="mb-4 rounded-xl bg-error-soft p-4 text-error">
      {banner}
    </p>
  );

  if (!desktop && view === "list") {
    return (
      <div className="px-4 pt-2 pb-6">
        {toolbar}
        {bannerView}
        {opening ? (
          <p className="pt-2 text-ink-sub">대화를 불러오고 있어요...</p>
        ) : (
          <SessionList
            currentSessionId={sessionId}
            disabled={creating}
            onOpen={(id) => void openSession(id)}
            onDeleted={onDeleted}
          />
        )}
      </div>
    );
  }

  // 이전 대화와 재시도에서도 일반 답변만 순서대로 셉니다.
  let answerCount = 0;

  return (
    <div className="px-4 pt-2 lg:grid lg:min-h-[380px] lg:flex-1 lg:grid-rows-[minmax(0,1fr)] lg:grid-cols-[minmax(0,1fr)_minmax(0,2fr)] lg:items-start lg:gap-6">
      {visit === "list" ? (
        <VisitListDialog onClose={() => setVisit(null)} onChange={syncSavedIds} />
      ) : visit && (
        <VisitSaveDialog
          text={visit.text}
          onClose={() => setVisit(null)}
          onSave={async (text) => {
            const saved = await addVisitQuestion(visit.messageId, text);
            setSavedIds((prev) => new Set(prev).add(visit.messageId));
            return saved.question_text;
          }}
        />
      )}
      {desktop && (
        <aside className="max-h-full overflow-y-auto rounded-3xl bg-white p-4 shadow-card">
          <h2 className="-mx-4 -mt-4 mb-4 rounded-t-3xl bg-olive-soft p-4 text-xl font-extrabold text-olive-ink">이전 대화</h2>
          <SessionList
            refreshKey={historyVersion}
            currentSessionId={sessionId}
            disabled={busy}
            onOpen={(id) => void openSession(id)}
            onDeleted={onDeleted}
          />
        </aside>
      )}
      <div className="chat-panel min-w-0 lg:flex lg:h-full lg:flex-col lg:rounded-3xl lg:border lg:border-line lg:bg-leaf-soft lg:p-4 lg:shadow-card">
        {toolbar}
        <div ref={messagesRef} className="chat-messages max-lg:pb-[calc(var(--limit-height,9rem)+1rem)] lg:flex-1 lg:overflow-y-auto lg:overscroll-contain lg:px-1">
          {!desktop && bannerView}
          <div className="mb-6 flex items-start gap-2 lg:max-w-[85%]">
            <ChatFairy pose="think" />
            <p className="chat-bubble min-w-0 bg-olive-soft p-4 leading-7 text-balance break-keep [overflow-wrap:anywhere]">
              <strong className={`mb-2 block text-[26px] leading-[1.3] text-balance max-[359px]:text-2xl font-normal text-olive-ink ${greetingFont?.loaded !== false ? "chat-greeting" : ""} ${greetingFont?.text === greeting ? "" : "opacity-0"}`}>
                {greeting}
              </strong>
              복용 중인 약에 대해 안내해 드릴게요.<br />
              어떤 점이 궁금하신가요?
            </p>
          </div>
          {messages.length === 0 && suggestions === "failed" && (
            <div className="flex flex-col items-end gap-2">
              <p role="status" className="text-right break-keep text-ink-sub">추천 질문을 불러오지 못했어요.</p>
              <button
                type="button"
                onClick={() => setSuggestions("loading")}
                className="tap rounded-2xl border border-olive-line bg-white px-4 font-bold text-olive-ink shadow-card hover:bg-leaf-soft"
              >
                추천 질문 다시 불러오기
              </button>
            </div>
          )}
          {messages.length === 0 && suggestions === "loading" && (
            <p role="status" className="text-right text-ink-sub">추천 질문을 불러오고 있어요.</p>
          )}
          {messages.length === 0 && Array.isArray(suggestions) && suggestions.length > 0 && (
            <div className="flex flex-col items-end gap-2">
              <p className="font-bold text-olive-ink">이런 질문은 어떠세요?</p>
              {suggestions.map((s) => (
                <button
                  key={s.text}
                  disabled={busy || !!limit}
                  className="tap max-w-full rounded-2xl border border-olive-line bg-white px-4 py-2 text-left font-semibold break-keep text-olive-ink shadow-card hover:bg-leaf-soft disabled:opacity-50 [overflow-wrap:anywhere]"
                  onClick={() => void ask({ content: s.text, is_recommended_question: true })}
                >
                  {s.text}
                </button>
              ))}
            </div>
          )}

          {messages.map((m) => {
            if (m.role === "user") return (
              <p
                key={m.id}
                className="mb-4 ml-auto w-fit max-w-[85%] rounded-2xl rounded-br-sm bg-olive px-4 py-3 leading-7 whitespace-pre-wrap text-white [overflow-wrap:anywhere]"
              >
                {m.text}
              </p>
            );
            const alternate = answerCount % 2 === 1;
            if (!m.emergency && !m.outOfScope && m.status === "done" && m.text) answerCount++;
            return (
              <AnswerBubble
                key={m.id}
                message={m}
                visitSaved={m.serverId !== undefined && savedIds.has(m.serverId)}
                onVisit={(messageId, text) => setVisit({ messageId, text })}
                alternate={alternate}
                retryDisabled={busy}
                emergencyRef={m.id === emergencyId ? emergencyRef : undefined}
                onRetry={limit ? undefined : () => retry(m)}
              />
            );
          })}
          <div ref={bottomRef} className="chat-end max-lg:scroll-mb-[calc(var(--limit-height,9rem)+1rem+var(--tabs-height,0px))]" />
        </div>

        {desktop && bannerView}
        <form
          ref={formRef}
          onSubmit={onSubmit}
          className="max-lg:app-bar z-[5] max-lg:bg-cream max-lg:px-4 lg:shrink-0 pt-4 max-lg:pb-[max(16px,env(safe-area-inset-bottom))]"
        >
          {limit && (
            <div className={`flex flex-1 flex-col items-center gap-2 rounded-2xl bg-whitegold-light p-3 text-center break-keep text-sun-ink ${limit.demoClosed ? "" : "landscape:flex-row"}`}>
              <div role="alert" className="flex-1 text-balance">
                <p>{limit.message}</p>
                <p className="mt-1">몸이 위급하면 119, 마음이 힘들면 <span className="whitespace-nowrap">109(24시간)로</span> 전화하세요</p>
              </div>
              {/* 입력창이 숨겨져 응급 질문을 보낼 수 없으므로 전화 버튼을 바로 보여 줍니다 (REQ-CHAT-004·006) */}
              <div className="flex shrink-0 flex-col items-center gap-2 max-lg:portrait:w-full landscape:flex-row">
                <div className="flex gap-2 max-lg:portrait:w-full">
                  {["119", "109"].map((number) => (
                    <a
                      key={number}
                      href={`tel:${number}`}
                      className="tap flex flex-1 items-center justify-center rounded-2xl bg-[#d64545] px-4 font-bold whitespace-nowrap text-white"
                    >
                      {number} 전화
                    </a>
                  ))}
                </div>
                {limit.demoClosed && (
                  <button type="button" onClick={() => void startKakao()} className="tap shrink-0 rounded-2xl bg-white px-4 font-bold text-olive-ink shadow-card">
                    카카오로 시작하기
                  </button>
                )}
              </div>
            </div>
          )}
          <div className={limit ? "hidden" : "flex gap-2"}>
            <textarea
              disabled={!!limit}
              value={input}
              onChange={(e) => sessionId !== null && setDraft(sessionId, e.target.value)}
              onKeyDown={(e) => {
                if (!desktop || e.key !== "Enter" || e.shiftKey || e.nativeEvent.isComposing) return;
                e.preventDefault();
                if (!e.repeat) e.currentTarget.form?.requestSubmit();
              }}
              maxLength={MAX_LENGTH}
              rows={2}
              placeholder={messages.length ? "이어서 물어보세요" : "궁금한 걸 물어보세요"}
              aria-label="질문 입력"
              aria-describedby="chat-input-count"
              className="min-w-0 flex-1 resize-none rounded-2xl border-[1.5px] border-olive-line bg-white px-4 py-2 text-base leading-6 shadow-card placeholder:text-ink-sub focus:border-olive focus:outline-olive"
            />
            <button
              type="submit"
              disabled={!input.trim() || busy || !!limit}
              className="tap rounded-2xl olive-action px-4 text-lg font-bold"
            >
              전송
            </button>
          </div>
          <p id="chat-input-count" hidden={!!limit} className="mt-2 text-right text-base tabular-nums text-ink-sub">
            {streaming && <span className="mr-3">답변 중</span>}
            <span className="sr-only">최대 {MAX_LENGTH}자 중 {input.length}자 입력</span>
            <span aria-hidden="true">{input.length}/{MAX_LENGTH}</span>
          </p>
        </form>
      </div>
    </div>
  );
}
