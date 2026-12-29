import { type ReactNode, useEffect, useRef, useState } from "react";
import { Link, useNavigate, useParams } from "react-router";
import { ApiError } from "@/shared/api/client";
import fairySad from "@/shared/assets/fairy-sad.webp";
import { changeDocType, deleteScan, getScan, type DocType, type ScanStatus } from "../api/scan";
import fairySearch from "../assets/fairy-search.png";
import "./ScanPage.css";
import ScanReviewForm from "./ScanReviewForm";

// /scans/:scanId 한 주소에서 상태에 따라 화면을 바꿉니다(명세 6-1).
// - uploaded: B-1-2 읽는 중 (2초마다 조회). 90초 시간 초과는 서버가 processing_started_at 기준으로
//   ocr_failed(timeout)로 바꿔 주므로 화면은 따로 세지 않아요(#168 채민님 리뷰).
//   네트워크가 계속 끊길 때만 대비해, 이 화면을 연(또는 문서 종류를 다시 고른) 뒤 2분이 지나면 조회를 멈춰요.
// - ocr_failed: B-1-2 실패 (서버 message 그대로) + [다시 찍기] / [직접 입력하기]
// - ocr_done: B-2 인식 결과 확인
// - confirmed: 홈으로 / expired: "파일이 삭제됐어요"
// 새로고침해도 같은 주소에서 이어서 볼 수 있어요.

const POLL_MS = 2000;
const SAFETY_MS = 120_000; // 서버 90초보다 넉넉하게
const TIMEOUT_MESSAGE = "인식에 실패했어요. 잠시 후 다시 올리거나 직접 입력해 주세요";
const STEP_TEXT = { reading: "처방전을 읽고 있어요", structuring: "약 정보를 정리하고 있어요" } as const;

export default function ScanPage() {
  const { scanId: param } = useParams();
  const scanId = Number(param);
  const navigate = useNavigate();
  const [scan, setScan] = useState<ScanStatus | null>(null);
  const [scanMissing, setScanMissing] = useState(false);
  const notFound = scanMissing || !Number.isInteger(scanId); // 주소의 번호가 숫자가 아니면 조회 없이 바로 '찾을 수 없음'
  const [timedOut, setTimedOut] = useState(false);
  const [busy, setBusy] = useState(false);
  const [cancelState, setCancelState] = useState<"idle" | "pending" | "failed">("idle");
  // 안전장치를 세기 시작한 시각: 이 화면을 연 시각, 문서 종류를 다시 고르면 그때부터
  // 0 = 아직 시작 전. 렌더 중에 Date.now()를 부르면 렌더마다 값이 달라져서 첫 effect에서 기록
  const startedAt = useRef(0);
  const [pollRound, setPollRound] = useState(0); // 문서 종류를 다시 고르면 조회를 다시 시작

  useEffect(() => {
    // 취소 결과를 확인하는 동안 늦게 도착한 인식 결과로 화면이 바뀌지 않게 한다.
    if (!Number.isInteger(scanId) || cancelState !== "idle") return;
    if (startedAt.current === 0) startedAt.current = Date.now();
    const ctrl = new AbortController();
    let timer: number | undefined;

    const tick = async () => {
      try {
        const res = await getScan(scanId, ctrl.signal);
        if (ctrl.signal.aborted) return;
        setScan(res);
        if (res.status === "confirmed") {
          void navigate("/", { replace: true });
          return;
        }
        if (res.status !== "uploaded") return;
        if (Date.now() - startedAt.current > SAFETY_MS) {
          setTimedOut(true);
          return;
        }
        timer = window.setTimeout(tick, POLL_MS);
      } catch (e) {
        if (ctrl.signal.aborted) return;
        if (e instanceof ApiError && e.status === 404) setScanMissing(true);
        else if (Date.now() - startedAt.current > SAFETY_MS) setTimedOut(true);
        else timer = window.setTimeout(tick, POLL_MS); // 잠깐 끊긴 것일 수 있어 계속 조회
      }
    };
    void tick();
    return () => {
      ctrl.abort();
      window.clearTimeout(timer);
    };
  }, [scanId, pollRound, navigate, cancelState]);

  const cancel = async () => {
    setCancelState("pending");
    try {
      await deleteScan(scanId);
      void navigate("/register", { replace: true });
    } catch (e) {
      if (e instanceof ApiError && e.status === 404) setScanMissing(true);
      else if (e instanceof ApiError && e.code === "DOCUMENT_ALREADY_CONFIRMED") void navigate("/", { replace: true });
      else setCancelState("failed");
    }
  };

  const retryAs = async (docType: DocType) => {
    setBusy(true);
    try {
      await changeDocType(scanId, docType);
      startedAt.current = Date.now();
      setTimedOut(false);
      setScan(null);
      setPollRound((n) => n + 1);
    } catch (e) {
      alert(e instanceof ApiError ? e.message : "다시 시도해 주세요");
    } finally {
      setBusy(false);
    }
  };

  if (notFound) {
    return (
      <Message title="처방전을 찾을 수 없어요">
        <Link to="/register" replace className="tap block rounded-2xl bg-olive py-4 text-center text-lg font-bold text-white">
          다시 올리기
        </Link>
      </Message>
    );
  }

  if (cancelState === "failed") {
    return (
      <div className="mx-auto flex min-h-[60vh] max-w-[480px] flex-col justify-center px-4 text-center">
        <p role="alert" className="text-xl font-bold">취소됐는지 확인할 수 없어요</p>
        <p className="mt-2 break-keep text-ink-sub">다시 취소하거나 처방전의 진행 상태를 확인해 주세요.</p>
        <button onClick={cancel} className="tap mt-6 rounded-2xl olive-action py-4 text-lg font-bold">
          다시 취소하기
        </button>
        <button
          onClick={() => {
            startedAt.current = Date.now();
            setCancelState("idle");
          }}
          className="tap mt-2 rounded-2xl bg-surface-muted py-4 text-lg font-bold"
        >
          진행 상태 확인하기
        </button>
      </div>
    );
  }

  if (!timedOut && (!scan || scan.status === "uploaded")) {
    const text = scan?.status === "uploaded" ? STEP_TEXT[scan.step] : STEP_TEXT.reading;
    return (
      <div className="flex min-h-[60vh] flex-col items-center justify-center px-4 text-center">
        <img src={fairySearch} alt="" className="scan-fairy h-36 w-auto lg:h-40" />
        <p className="mt-6 text-xl font-bold" aria-live="polite">
          {text}…
        </p>
        <p className="mt-2 text-ink-sub">보통 1분 안에 끝나요</p>
        <button onClick={cancel} disabled={cancelState === "pending"} className="tap mt-6 rounded-xl bg-surface-muted px-6 py-2 text-lg font-bold">
          {cancelState === "pending" ? "취소하는 중…" : "취소"}
        </button>
      </div>
    );
  }

  if (!scan || scan.status === "ocr_failed" || timedOut) {
    const message = scan?.status === "ocr_failed" ? scan.message : TIMEOUT_MESSAGE;
    const canRetype = scan?.status === "ocr_failed" && ["no_drug_found", "structure_error"].includes(scan.fail_reason);
    const other: DocType = scan?.doc_type === "pill_envelope" ? "prescription" : "pill_envelope";
    return (
      <ScanFailure message={message}>
        {canRetype && (
          <button onClick={() => retryAs(other)} disabled={busy} className="tap rounded-2xl bg-olive-soft py-3 text-lg font-bold text-olive-ink">
            {other === "pill_envelope" ? "약봉투로" : "처방전으로"} 다시 읽기
          </button>
        )}
        <Link to="/register" replace className="tap rounded-2xl olive-action py-3 text-lg font-bold">
          다시 찍기
        </Link>
        <Link to="/register/manual" replace className="tap rounded-2xl border border-olive bg-white py-3 text-lg font-bold text-olive-ink">
          직접 입력하기
        </Link>
      </ScanFailure>
    );
  }

  if (scan.status === "expired") {
    return (
      <Message title="파일이 삭제됐어요. 다시 올려 주세요">
        <Link to="/register" replace className="tap block rounded-2xl bg-olive py-4 text-center text-lg font-bold text-white">
          다시 올리기
        </Link>
      </Message>
    );
  }

  if (scan.status === "ocr_done") return <ScanReviewForm scanId={scanId} scan={scan} onChangeDocType={(d) => void retryAs(d)} />;

  return null; // confirmed: 위에서 홈으로 이동
}

function ScanFailure({ message, children }: { message: string; children: ReactNode }) {
  const end = message.indexOf(". ") + 1;
  const title = end ? message.slice(0, end) : message;
  const detail = end ? message.slice(end).trim() : "";
  return (
    <div className="mx-auto flex min-h-[calc(100dvh-5rem-var(--tabs-height,0px))] max-w-md flex-col items-center justify-center px-4 py-2 text-center break-keep">
      <img src={fairySad} alt="" className="mb-4 size-28 [@media(max-height:700px)]:hidden" />
      <h2 className="text-2xl font-bold">{title}</h2>
      {detail && <p className="mt-2 text-lg text-balance text-ink-sub">{detail}</p>}
      <div className="mt-7 grid w-full max-w-xs gap-3 [@media(max-height:700px)]:mt-3 [@media(max-height:700px)]:gap-2 [@media(max-height:700px)]:[&>*]:py-1">{children}</div>
    </div>
  );
}

function Message({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div className="px-4 pt-6 text-center">
      <p className="text-xl leading-relaxed font-bold">{title}</p>
      <div className="mt-6 grid gap-2">{children}</div>
    </div>
  );
}
