import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useLocation, useNavigate } from "react-router";
import { useAuth } from "@/app/providers/AuthProvider";
import { ApiError } from "@/shared/api/client";
import { createPartnerInvite, endPartnerLink, getPartnerLinks, saveKakaoConsent } from "@/shared/api/partner";
import type { PartnerLinkAsMember, PartnerLinksResponse } from "@/shared/api/types";
import { USE_MOCK } from "@/shared/config/env";
import { goKakaoConsent } from "@/shared/lib/kakao";
import DoneCheck from "@/shared/ui/DoneCheck";

// E-3 파트너 칸 (2차, REQ-NOTI-006, 명세 7-G). 약을 30분 넘게 체크하지 않으면 가족(파트너)에게 카카오톡으로 알립니다.
// 없음(동의 + [파트너 초대]) → 초대 중(링크 복사·보내기·만료 시각) → 연결됨([연결 끊기]) → 잠시 꺼짐([다시 켜기])
// 카카오 추가 동의(메시지 전송·친구 목록)는 [파트너 초대]를 처음 누를 때 받고, 돌아오면 바로 초대 링크를 만듭니다.

const HERE = "/my/notifications";
const CARD = "rounded-3xl bg-white p-4 shadow-card [overflow-wrap:anywhere]";
const PRIMARY = "tap w-full rounded-2xl olive-action py-4 text-lg font-bold";
const SECONDARY = "tap w-full rounded-2xl border-[1.5px] border-line bg-white py-4 text-lg font-bold disabled:opacity-60";
const PAUSED_REASON: Record<string, string> = {
  token_expired: "카카오 연결이 끝났어요.",
  consent_withdrawn: "카카오톡 메시지 보내기 동의가 꺼졌어요.",
};

function focusEndError(node: HTMLParagraphElement | null) {
  node?.focus();
}

function kstDateTime(iso: string): string {
  return new Date(iso).toLocaleString("ko-KR", { timeZone: "Asia/Seoul", month: "long", day: "numeric", hour: "numeric", minute: "2-digit" });
}

export default function PartnerSection() {
  const { me } = useAuth();
  const loc = useLocation();
  const navigate = useNavigate();
  // 카카오 추가 동의에서 돌아올 때 콜백이 남긴 표시. 한 번 읽고 주소의 state는 비웁니다
  const [returned] = useState(() => loc.state as { partnerAfter?: "invite" | "consented"; partnerError?: string } | null);
  const [links, setLinks] = useState<PartnerLinksResponse | null>(null);
  const [loadFailed, setLoadFailed] = useState(false);
  const [completed, setCompleted] = useState("");
  const loading = useRef(false);
  const [agree, setAgree] = useState(returned?.partnerAfter === "invite");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(returned?.partnerError ?? "");
  const [copyResult, setCopyResult] = useState<"success" | "failed" | null>(null);
  const copyAttempt = useRef(0);
  const endDialog = useRef<HTMLDialogElement>(null);
  const ending = useRef(false);
  const [endError, setEndError] = useState("");
  const autoInvited = useRef(false);

  const load = useCallback(() => {
    if (loading.current) return Promise.resolve(null);
    loading.current = true;
    return getPartnerLinks()
      .then((res) => {
        setLinks(res);
        setCompleted("");
        return res;
      })
      .catch(() => {
        setLoadFailed(true);
        return null;
      })
      .finally(() => { loading.current = false; });
  }, []);

  // 변경 직후에는 이전 링크가 만료될 수 있다. 재시도는 조회만 반복한다.
  const reload = useCallback((message: string) => {
    copyAttempt.current++;
    setCopyResult(null);
    setLinks(null);
    setLoadFailed(false);
    setCompleted(message);
    return load();
  }, [load]);

  const consentThen = useCallback(
    async (after?: "invite") => {
      if (USE_MOCK) {
        await saveKakaoConsent("mock"); // 가짜 모드는 카카오로 보내지 않고 동의한 것으로 봄
        await reload("카카오 동의를 마쳤어요.");
        return;
      }
      if (!goKakaoConsent(HERE, after)) setError("지금은 카카오 동의를 진행할 수 없어요. 잠시 후 다시 시도해 주세요.");
    },
    [reload],
  );

  const invite = useCallback(async () => {
    setBusy(true);
    setError("");
    try {
      await createPartnerInvite();
      await reload("초대 링크를 만들었어요.");
    } catch (e) {
      if (e instanceof ApiError && e.code === "KAKAO_CONSENT_REQUIRED") return void consentThen("invite");
      setError(e instanceof ApiError ? e.message : "초대 링크를 만들지 못했어요. 다시 시도해 주세요");
    } finally {
      setBusy(false);
    }
  }, [consentThen, reload]);

  useEffect(() => {
    if (returned) void navigate(HERE, { replace: true, state: null });
    if (me?.is_demo) return;
    void load().then((res) => {
      // 추가 동의를 마치고 돌아왔으면 [파트너 초대]를 다시 누르지 않아도 링크를 만듦
      if (res && returned?.partnerAfter === "invite" && res.as_member === null && !autoInvited.current) {
        autoInvited.current = true;
        void invite();
      }
    });
  }, [invite, load, me?.is_demo, navigate, returned]);

  const openEndDialog = () => {
    setEndError("");
    endDialog.current?.showModal();
  };

  const end = async (link: PartnerLinkAsMember) => {
    if (ending.current) return;
    ending.current = true;
    setEndError("");
    setBusy(true);
    setError("");
    try {
      await endPartnerLink(link.partner_link_id);
      endDialog.current?.close();
      await reload(link.status === "invited" ? "초대를 취소했어요." : "파트너 연결을 끊었어요.");
    } catch (e) {
      const message = e instanceof ApiError && e.message ? e.message : "연결을 끊지 못했어요. 다시 시도해 주세요";
      if (link.status === "invited") setError(message);
      else setEndError(message);
    } finally {
      ending.current = false;
      setBusy(false);
    }
  };

  const copy = async (url: string) => {
    const attempt = ++copyAttempt.current;
    setCopyResult(null);
    try {
      await navigator.clipboard.writeText(url);
      if (attempt === copyAttempt.current) setCopyResult("success");
    } catch {
      if (attempt === copyAttempt.current) setCopyResult("failed");
    }
  };

  const share = (url: string) =>
    navigator.share({ title: "다올 파트너 초대", text: "약 챙기는 걸 같이 봐 줄래요? 링크를 눌러 연결해 주세요.", url }).catch(() => {
      /* 보내기 창을 닫은 경우 */
    });

  const own = links?.as_member ?? null;

  return (
    <section aria-labelledby="partner-title" className="space-y-3">
      <h2 id="partner-title" className="pt-4 text-xl font-bold">
        파트너 알림
      </h2>

      {me?.is_demo ? (
        <div className={CARD}>
          <p className="text-[16px] text-ink-sub">약을 깜빡하면 가족에게 카카오톡으로 알려요. 카카오로 시작하면 쓸 수 있어요.</p>
        </div>
      ) : loadFailed ? (
        <div className={`${CARD} text-center text-balance break-keep`}>
          <div role="alert">
            <p className="font-bold">{completed || "파트너 정보를 불러오지 못했어요"}</p>
            <p className="mt-2 text-ink-sub">
              {completed ? "변경된 파트너 정보를 불러오지 못했어요." : "잠시 후 다시 시도해 주세요."}
            </p>
          </div>
          <button
            type="button"
            className="tap mt-4 rounded-2xl olive-action px-6 font-bold"
            onClick={() => void reload(completed)}
          >
            다시 불러오기
          </button>
        </div>
      ) : !links ? (
        <p role="status" className="text-ink-sub">파트너 정보를 불러오는 중이에요…</p>
      ) : own === null ? (
        <div className={`${CARD} space-y-4 break-keep`}>
          <p className="text-base text-pretty text-ink-sub">
            약을 30분 넘게 체크하지 않으면 가족(파트너)에게 카카오톡으로 알려요. 파트너는 카카오톡 친구여야 하고, 약 이름은 알리지 않아요.
          </p>
          <label className="tap relative flex min-h-12 cursor-pointer items-center gap-2 text-base">
            <input
              type="checkbox"
              className="peer absolute size-[30px] cursor-pointer opacity-0"
              checked={agree}
              disabled={busy}
              onChange={(e) => setAgree(e.target.checked)}
            />
            <span
              aria-hidden
              className="grid size-[30px] flex-none place-items-center rounded-full border-2 border-olive-line bg-white text-white peer-checked:border-olive peer-checked:bg-olive peer-focus-visible:outline-2 peer-focus-visible:outline-offset-2 peer-focus-visible:outline-olive"
            >
              <DoneCheck checked={agree} />
            </span>
            <span>
              약을 체크하지 <span className="whitespace-nowrap">않았을 때</span> 파트너에게{" "}
              <span className="whitespace-nowrap">알리는 데</span> <span className="whitespace-nowrap">동의해요 (필수)</span>
            </span>
          </label>
          <button
            type="button"
            className={PRIMARY}
            disabled={!agree || busy}
            onClick={() => (links.kakao_consented ? void invite() : void consentThen("invite"))}
          >
            {busy ? "초대 링크를 만드는 중…" : "파트너 초대"}
          </button>
          {!links.kakao_consented && <p className="text-base text-pretty text-ink-sub">처음 한 번은 카카오에서 메시지 보내기·친구 목록 동의를 받아요.</p>}
        </div>
      ) : own.status === "invited" && own.invite_url ? (
        <div className={`${CARD} space-y-3`}>
          <p className="text-lg font-bold text-balance break-keep">초대 링크를 파트너에게 보내 주세요</p>
          <p className="rounded-xl bg-cream p-3 text-base text-balance break-all select-all">{own.invite_url}</p>
          {own.invite_expires_at && (
            <p className="text-base break-keep text-ink-sub">
              <span className="whitespace-nowrap">{kstDateTime(own.invite_expires_at)}까지</span>{" "}
              <span className="whitespace-nowrap">쓸 수 있어요.</span>
            </p>
          )}
          <div className="grid grid-cols-2 gap-2">
            <button type="button" className={PRIMARY} disabled={busy} onClick={() => void copy(own.invite_url!)}>
              {copyResult === "success" ? "복사했어요" : "링크 복사"}
            </button>
            {"share" in navigator ? (
              <button type="button" className={SECONDARY} disabled={busy} onClick={() => void share(own.invite_url!)}>
                보내기
              </button>
            ) : (
              <button type="button" className={SECONDARY} disabled={busy} onClick={() => void invite()}>
                새 링크
              </button>
            )}
          </div>
          {copyResult === "failed" && (
            <p role="alert" className="text-base text-balance break-keep text-error">
              복사하지 못했어요. 링크를 길게 눌러 복사해 주세요
            </p>
          )}
          <button type="button" className="tap w-full py-2 text-base text-ink-sub underline underline-offset-4" disabled={busy} onClick={() => void end(own)}>
            초대 취소
          </button>
        </div>
      ) : own.status === "active" ? (
        <div className={`${CARD} space-y-3`}>
          <p className="text-lg font-bold break-keep">{own.partner_nickname}님에게 알리고 있어요</p>
          <p className="text-[16px] break-keep text-ink-sub">약을 30분 넘게 체크하지 않으면 {own.partner_nickname}님에게 카카오톡으로 알려요.</p>
          <button type="button" className={SECONDARY} disabled={busy} onClick={openEndDialog}>
            연결 끊기
          </button>
        </div>
      ) : own.status === "paused" ? (
        <div className={`${CARD} space-y-3`}>
          <p className="text-lg font-bold">파트너 알림이 잠시 꺼져 있어요</p>
          <p className="text-[16px] text-ink-sub">
            {PAUSED_REASON[own.paused_reason ?? ""] ?? ""} [다시 켜기]를 눌러 카카오 동의를 다시 해 주세요.
          </p>
          {returned?.partnerAfter === "consented" && (
            <p className="text-[16px] break-keep text-[#c0502a]">
              {own.partner_nickname}님이 카카오톡 친구 목록에 보이지 않아요. 연결을 끊고 다시 초대해 주세요.
            </p>
          )}
          <div className="grid grid-cols-2 gap-2">
            <button type="button" className={PRIMARY} onClick={() => void consentThen()}>
              다시 켜기
            </button>
            <button type="button" className={SECONDARY} disabled={busy} onClick={openEndDialog}>
              연결 끊기
            </button>
          </div>
        </div>
      ) : null}

      {links && links.as_partner.length > 0 && (
        <div className={CARD}>
          <p className="text-[16px]">
            내가 챙기는 분: <span className="font-bold">{links.as_partner.map((l) => l.member_nickname).join(", ")}</span>
          </p>
          <Link to="/partner" className="tap mt-2 inline-block text-[16px] text-ink-sub underline">
            파트너 화면 보기
          </Link>
        </div>
      )}

      {error && (
        <p role="alert" className="text-[16px] text-balance break-keep text-error [overflow-wrap:anywhere]">
          {error}
        </p>
      )}

      {own && (own.status === "active" || own.status === "paused") && (
        <dialog
          ref={endDialog}
          aria-labelledby="partner-end-title"
          aria-describedby="partner-end-description"
          className="fixed inset-x-0 top-auto bottom-0 mx-auto max-h-dvh w-full max-w-[480px] overscroll-contain rounded-t-3xl bg-white text-ink backdrop:bg-ink/40 sm:inset-y-0 sm:my-auto sm:rounded-3xl"
          onCancel={(e) => { if (ending.current) e.preventDefault(); }}
          onKeyDown={(e) => {
            if (e.key !== "Tab") return;
            e.preventDefault();
            if (ending.current) return;
            const [keep, disconnect] = e.currentTarget.querySelectorAll("button");
            if (e.target === keep || (e.target !== disconnect && e.shiftKey)) disconnect.focus();
            else keep.focus();
          }}
          onClick={(e) => {
            if (e.target === e.currentTarget && !ending.current) e.currentTarget.close();
          }}
        >
          <div className="px-4 pt-6 pb-[max(24px,env(safe-area-inset-bottom))] break-keep [overflow-wrap:anywhere]">
            <h2 id="partner-end-title" className="mb-2 text-xl font-bold">{own.partner_nickname}님과 연결을 끊을까요?</h2>
            <p id="partner-end-description" className="text-balance text-ink-sub">더 이상 알리지 않아요. 다시 알리려면 새로 초대해야 해요.</p>
            {endError && (
              <p ref={focusEndError} tabIndex={-1} role="alert" className="mt-4 rounded-2xl bg-error-soft px-4 py-3 text-balance text-error outline-none">{endError}</p>
            )}
            <div className="mt-6 grid grid-cols-2 gap-2">
              <button type="button" disabled={busy} onClick={() => endDialog.current?.close()} className="tap rounded-2xl bg-surface-muted py-3 font-bold">
                그대로 둘래요
              </button>
              <button type="button" disabled={busy} onClick={() => void end(own)} className="tap rounded-2xl bg-error py-3 font-bold text-white">
                {busy ? "끊는 중…" : "연결 끊기"}
              </button>
            </div>
          </div>
        </dialog>
      )}
    </section>
  );
}
