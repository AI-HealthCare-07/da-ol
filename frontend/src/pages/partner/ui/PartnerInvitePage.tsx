import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { useNavigate, useParams } from "react-router";
import { useAuth } from "@/app/providers/AuthProvider";
import { getMe } from "@/shared/api/auth";
import { ApiError, isSessionExpired } from "@/shared/api/client";
import { acceptPartnerInvite, previewPartnerInvite } from "@/shared/api/partner";
import type { PartnerInvitePreview } from "@/shared/api/types";
import { USE_MOCK } from "@/shared/config/env";
import { TERMS } from "@/shared/config/terms";
import { goKakaoLogin, KAKAO_LOGIN_UNAVAILABLE } from "@/shared/lib/kakao";
import { CARD, Check, ErrorText, KAKAO, Modal, PartnerFrame, PRIMARY, kstDateTime } from "./parts";

// 파트너 초대 화면 /partner/invite/:token (2차, REQ-NOTI-006·USER-002 파트너 간단 가입, 명세 7-G)
// 로그인 전: 누가 초대했는지 보여 주고 카카오 로그인(친구 목록 제공 동의 포함) → 이 화면으로 돌아옴
// 로그인 뒤: 간단 동의 3개 → [연결하기] → 파트너 화면. 회원의 약 이름·건강 정보는 보여 주지 않습니다.

type AcceptedLink = Awaited<ReturnType<typeof acceptPartnerInvite>>;
type ConsentKey = "agree_terms" | "agree_privacy" | "agree_partner_receive";

const PRIVACY = [
  "수집 항목: 카카오 회원번호, 카카오 닉네임, 카카오톡 친구 구분값(메시지를 받을 사람을 찾는 데만 씀)",
  "이용 목적: 파트너 연결, 회원의 미복용·체크 알림을 카카오톡으로 전달",
  "처리 위탁: 서버·DB 운영은 Amazon Web Services(호주)에 맡겨요.",
  "보관 기간: 탈퇴 후 30일. 연결을 끊으면 더 이상 알림을 보내지 않아요.",
  "거부 방법: 동의하지 않으면 돼요. 다만 파트너로 연결할 수 없어요.",
].join("\n");

function receiveBody(nickname: string) {
  return [
    `${nickname}님이 약을 30분 넘게 체크하지 않으면, ${nickname}님의 카카오톡으로 나에게 알림 메시지가 와요.`,
    "알림에는 약 이름을 넣지 않아요. 아침·점심·저녁·자기 전 중 언제 약인지만 알려 드려요.",
    `${nickname}님이 약을 체크하면 한 번 더 알려 드려요.`,
    "연결은 언제든 파트너 화면에서 끊을 수 있어요.",
  ].join("\n");
}

export default function PartnerInvitePage() {
  const { token = "" } = useParams();
  return <PartnerInvite key={token} token={token} />;
}

function PartnerInvite({ token }: { token: string }) {
  const navigate = useNavigate();
  const { status, applyMe } = useAuth();
  const [preview, setPreview] = useState<PartnerInvitePreview | "expired" | "failed" | "retrying" | null>(null);
  const [agreed, setAgreed] = useState<Record<ConsentKey, boolean>>({
    agree_terms: false,
    agree_privacy: false,
    agree_partner_receive: false,
  });
  const [viewing, setViewing] = useState<{ label: string; body: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const [acceptedLink, setAcceptedLink] = useState<AcceptedLink | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [kakaoError, setKakaoError] = useState("");
  const friendNotice = useRef<HTMLElement>(null);
  const friendConsent = useRef<HTMLButtonElement>(null);

  useLayoutEffect(() => {
    if (error?.code !== "NOT_KAKAO_FRIEND") return;
    friendConsent.current?.focus({ preventScroll: true });
    friendNotice.current?.scrollIntoView({ block: "center" });
  }, [error]);

  const loading = preview === null || preview === "retrying";
  useEffect(() => {
    if (!loading) return;
    let active = true;
    previewPartnerInvite(token)
      .then((result) => {
        if (active) setPreview(result);
      })
      .catch((e: unknown) => {
        if (active) setPreview(e instanceof ApiError && e.status === 410 ? "expired" : "failed");
      });
    return () => {
      active = false;
    };
  }, [token, loading]);

  // 수락한 초대는 다시 사용할 수 없으므로 이후에는 회원 정보만 재조회합니다.
  const finishLink = async (link: AcceptedLink) => {
    setBusy(true);
    try {
      if (!USE_MOCK) applyMe(await getMe());
      void navigate("/partner", { replace: true, state: { justLinkedId: link.partner_link_id } });
    } catch (e) {
      if (isSessionExpired(e)) {
        void navigate("/login", {
          replace: true,
          state: { from: "/partner", error: "파트너 연결을 마쳤어요. 다시 로그인해 주세요." },
        });
        return;
      }
      setAcceptedLink(link);
    } finally {
      setBusy(false);
    }
  };

  if (acceptedLink !== null)
    return (
      <PartnerFrame title="파트너 초대">
        <section className={`${CARD} break-keep [overflow-wrap:anywhere]`}>
          <p className="text-xl font-bold text-olive-ink">{acceptedLink.member_nickname}님과 연결되었어요</p>
          <p role="status" className="mt-2 text-ink-sub">
            {busy ? "회원 정보를 불러오는 중이에요…" : "회원 정보를 불러오지 못했어요. 잠시 후 다시 불러와 주세요."}
          </p>
          <button type="button" className={`${PRIMARY} mt-4`} disabled={busy} onClick={() => void finishLink(acceptedLink)}>
            다시 불러오기
          </button>
        </section>
      </PartnerFrame>
    );

  if (preview === "expired" || error?.status === 410)
    return (
      <PartnerFrame title="파트너 초대">
        <section className={`${CARD} break-keep`} role="status">
          <p className="text-lg font-bold">이 초대 링크는 더 이상 사용할 수 없어요</p>
          <p className="mt-2 text-[16px] text-ink-sub">초대한 분께 새 링크를 보내 달라고 해 주세요.</p>
        </section>
      </PartnerFrame>
    );
  if (preview === "failed" || preview === "retrying")
    return (
      <PartnerFrame title="파트너 초대">
        <section className={`${CARD} break-keep`}>
          <p className="text-lg font-bold" role="status">초대를 불러오지 못했어요</p>
          <button type="button" className={`${PRIMARY} mt-4`} disabled={loading} onClick={() => setPreview("retrying")}>
            {loading ? "불러오는 중…" : "다시 불러오기"}
          </button>
        </section>
      </PartnerFrame>
    );
  if (!preview || status === "loading") return <PartnerFrame title="파트너 초대"><p className="text-ink-sub">불러오는 중이에요…</p></PartnerFrame>;

  const nick = preview.member_nickname;
  const returnTo = `/partner/invite/${token}`;
  const startLogin = () => {
    if (!goKakaoLogin({ withFriends: true, returnTo })) setKakaoError(KAKAO_LOGIN_UNAVAILABLE);
  };
  const consents: { key: ConsentKey; label: string; body: string }[] = [
    { key: "agree_terms", label: "서비스 이용약관", body: TERMS },
    { key: "agree_privacy", label: "개인정보 수집·이용", body: PRIVACY },
    { key: "agree_partner_receive", label: `${nick}님의 미복용 알림 받기`, body: receiveBody(nick) },
  ];
  const allAgreed = consents.every((c) => agreed[c.key]);

  const accept = async () => {
    if (busy || !allAgreed) return;
    setKakaoError("");
    setBusy(true);
    setError(null);
    try {
      const res = await acceptPartnerInvite(token, agreed);
      await finishLink(res);
    } catch (e) {
      setError(e instanceof ApiError ? e : new ApiError(500, { code: "INTERNAL_ERROR", message: "연결하지 못했어요. 다시 시도해 주세요" }));
      setBusy(false);
    }
  };

  return (
    <PartnerFrame title="파트너 초대">
      <section className={`${CARD} [overflow-wrap:anywhere]`}>
        <p className="text-xl font-bold">{nick}님이 파트너로 초대했어요</p>
        <ul className="mt-3 list-disc space-y-1 pl-5 text-[16px] text-ink-sub">
          <li>{nick}님이 약을 30분 넘게 체크하지 않으면 카카오톡으로 알려 드려요.</li>
          <li>{nick}님의 약 이름이나 건강 정보는 보이지 않아요.</li>
          <li>{nick}님과 카카오톡 친구여야 연결할 수 있어요.</li>
        </ul>
        <p className="mt-3 text-[15px] text-ink-sub">{kstDateTime(preview.invite_expires_at)}까지 쓸 수 있는 초대예요.</p>
      </section>

      {status === "guest" ? (
        <>
          <p className="text-[16px] text-ink-sub">카카오로 로그인하면 이 화면으로 돌아와요. 카카오 친구 목록 제공에도 동의해 주세요.</p>
          {kakaoError && <ErrorText>{kakaoError}</ErrorText>}
          <button type="button" className={KAKAO} onClick={startLogin}>
            카카오로 시작하기
          </button>
        </>
      ) : (
        <>
          <section className="space-y-2 rounded-2xl bg-white p-4">
            <button
              type="button"
              aria-pressed={allAgreed}
              disabled={busy}
              onClick={() => setAgreed(Object.fromEntries(consents.map((c) => [c.key, !allAgreed])) as Record<ConsentKey, boolean>)}
              className="tap flex w-full items-center gap-2 text-left text-lg font-bold"
            >
              <Check on={allAgreed} /> 전체 동의
            </button>
            <div className="border-t border-line" />
            {consents.map((c) => (
              <div key={c.key} className="flex items-center gap-2">
                <button
                  type="button"
                  aria-pressed={agreed[c.key]}
                  disabled={busy}
                  onClick={() => setAgreed((a) => ({ ...a, [c.key]: !a[c.key] }))}
                  className="tap flex min-w-0 flex-1 items-center gap-2 text-left text-[16px]"
                >
                  <Check on={agreed[c.key]} />
                  <span className="min-w-0 break-keep [overflow-wrap:anywhere]">
                    {c.label} <span className="whitespace-nowrap text-sun-ink">(필수)</span>
                  </span>
                </button>
                <button
                  type="button"
                  aria-label={`${c.label} 동의 내용 보기`}
                  onClick={() => setViewing(c)}
                  className="tap shrink-0 text-[15px] text-ink-sub underline"
                >
                  보기
                </button>
              </div>
            ))}
          </section>
          {error?.code === "NOT_KAKAO_FRIEND" ? (
            <section ref={friendNotice} className={`${CARD} break-keep [overflow-wrap:anywhere]`}>
              <ErrorText>{error.message}</ErrorText>
              <p id="friend-guide" className="mt-2 text-[16px] text-ink-sub">
                {nick}님과 카카오톡 친구인지 확인해 주세요. 친구인데도 안 되면 카카오 친구 목록 제공에 동의한 뒤 다시 눌러 주세요.
              </p>
              {kakaoError && <ErrorText>{kakaoError}</ErrorText>}
              <button ref={friendConsent} type="button" aria-describedby="friend-guide" className={`${KAKAO} mt-3`} onClick={startLogin}>
                친구 목록 제공 동의하기
              </button>
            </section>
          ) : error && <ErrorText>{error.message}</ErrorText>}
          <button type="button" className={PRIMARY} disabled={!allAgreed || busy} onClick={() => void accept()}>
            {busy ? "연결하는 중…" : "연결하기"}
          </button>
        </>
      )}

      {viewing && (
        <Modal scrollBody title={viewing.label} onClose={() => setViewing(null)}>
          <p tabIndex={0} className="min-h-0 max-h-[60dvh] overflow-y-auto whitespace-pre-wrap text-[16px] leading-7 text-ink focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-olive">{viewing.body}</p>
          <button onClick={() => setViewing(null)} className="tap mt-6 w-full shrink-0 rounded-xl olive-action py-2 font-bold">
            확인
          </button>
        </Modal>
      )}
    </PartnerFrame>
  );
}
