import { useEffect, useState } from "react";
import { Link, useLocation, useNavigate } from "react-router";
import { useAuth } from "@/app/providers/AuthProvider";
import { ApiError } from "@/shared/api/client";
import { endPartnerLink, getPartnerLinks } from "@/shared/api/partner";
import type { PartnerLinksResponse } from "@/shared/api/types";
import { withdrawPartner } from "../api/withdraw";
import { CARD, ErrorText, Modal, PartnerFrame, PRIMARY, SECONDARY } from "./parts";

// 파트너 화면 /partner (2차, REQ-NOTI-006). 카카오톡 알림의 [다올 열기]가 여는 곳
// 내가 챙기는 회원과 [연결 끊기]만 보여 줍니다. 회원의 복용 기록·통계는 보여 주지 않습니다(NFR-018).
// 추가 정보 입력 전 파트너는 마이페이지(E-1)에 못 가므로 로그아웃·회원탈퇴를 이 화면에 둡니다(#356 리뷰).

export default function PartnerHomePage() {
  const { me, signOut } = useAuth();
  const loc = useLocation();
  const incomingId = (loc.state as { justLinkedId?: number } | null)?.justLinkedId;
  const [linkedId, setLinkedId] = useState(incomingId);
  const [links, setLinks] = useState<PartnerLinksResponse | null>(null);
  const [retryState, setRetryState] = useState<"idle" | "error" | "retrying">("idle");
  const [refreshCount, setRefreshCount] = useState(0);
  const [ending, setEnding] = useState<{ id: number; nickname: string; error?: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const navigate = useNavigate();
  const [withdrawing, setWithdrawing] = useState<"confirm" | "busy" | null>(null);
  const [withdrawError, setWithdrawError] = useState("");

  const justLinked = links?.as_partner.find((link) => link.partner_link_id === linkedId)?.member_nickname;

  // 새로고침하거나 뒤로 돌아왔을 때 완료 안내를 다시 띄우지 않습니다.
  useEffect(() => {
    if (incomingId != null) void navigate("/partner", { replace: true, state: null });
  }, [incomingId, navigate]);

  useEffect(() => {
    let active = true;
    getPartnerLinks()
      .then((res) => {
        if (!active) return;
        setLinks(res);
        setRetryState("idle");
      })
      .catch(() => {
        if (active) setRetryState("error");
      });
    return () => {
      active = false;
    };
  }, [refreshCount]);

  const refresh = () => {
    setRetryState((state) => (state === "idle" ? "idle" : "retrying"));
    setRefreshCount((count) => count + 1);
  };

  const end = async () => {
    if (!ending || busy) return;
    setBusy(true);
    setEnding({ ...ending, error: undefined });
    try {
      await endPartnerLink(ending.id);
      setLinks((current) =>
        current && { ...current, as_partner: current.as_partner.filter((link) => link.partner_link_id !== ending.id) },
      );
      if (ending.id === linkedId) setLinkedId(undefined);
      setEnding(null);
      refresh();
    } catch (e) {
      setEnding({
        ...ending,
        error: e instanceof ApiError ? e.message : "연결을 끊지 못했어요. 다시 시도해 주세요",
      });
    } finally {
      setBusy(false);
    }
  };

  const withdraw = async () => {
    setWithdrawing("busy");
    setWithdrawError("");
    try {
      await withdrawPartner();
      await signOut();
      void navigate("/login", { replace: true, state: { error: "회원탈퇴가 완료되었어요. 30일 후 모든 기록이 삭제돼요." } });
    } catch (e) {
      setWithdrawError(e instanceof ApiError ? e.message : "탈퇴를 처리하지 못했어요. 잠시 후 다시 시도해 주세요");
      setWithdrawing("confirm");
    }
  };

  return (
    <PartnerFrame title="파트너 홈">
      {justLinked && (
        <section className="rounded-2xl bg-olive-soft p-5 break-keep text-olive-ink [overflow-wrap:anywhere]" role="status">
          <p className="text-lg font-bold">{justLinked}님과 연결되었어요</p>
          <p className="mt-1 text-[16px]">이제 {justLinked}님이 약을 깜빡하면 카카오톡으로 알려 드려요.</p>
        </section>
      )}

      {retryState !== "idle" && (
        <section className={CARD}>
          <ErrorText>{links ? "연결을 끊었어요. 목록을 갱신하지 못했어요." : "연결 목록을 불러오지 못했어요."}</ErrorText>
          <button type="button" className={`${SECONDARY} mt-3`} disabled={retryState === "retrying"} onClick={refresh}>
            {retryState === "retrying" ? "불러오는 중…" : "다시 불러오기"}
          </button>
        </section>
      )}
      {!links && retryState === "idle" && <p className="text-ink-sub">불러오는 중이에요…</p>}
      {links && retryState === "idle" && links.as_partner.length === 0 && (
        <section className={CARD} role="status">
          <p className="text-lg font-bold">연결된 분이 없어요</p>
          <p className="mt-2 text-[16px] text-ink-sub">가족이 보낸 파트너 초대 링크를 열면 여기서 연결돼요.</p>
        </section>
      )}
      {links?.as_partner.map((l) => (
        <section key={l.partner_link_id} className={CARD}>
          <p className="text-lg font-bold">{l.member_nickname}님의 파트너예요</p>
          <ul className="mt-2 list-disc space-y-1 pl-5 text-[16px] text-ink-sub">
            <li>약을 30분 넘게 체크하지 않으면 카카오톡으로 알려 드려요.</li>
            <li>알림 뒤에 약을 체크하면 한 번 더 알려 드려요.</li>
          </ul>
          <button
            type="button"
            aria-label={`${l.member_nickname}님과 연결 끊기`}
            className={`${SECONDARY} mt-4`}
            onClick={() => setEnding({ id: l.partner_link_id, nickname: l.member_nickname })}
          >
            연결 끊기
          </button>
        </section>
      ))}

      <div className="mt-auto space-y-2 pt-4">
        {me?.is_profile_completed ? (
          <Link to="/" className={`${PRIMARY} block text-center`}>
            다올 홈으로
          </Link>
        ) : (
          <>
            <section className={CARD}>
              <p className="text-lg font-bold">나도 다올로 약을 챙기고 싶다면</p>
              <p className="mt-1 text-[16px] text-ink-sub">처방전 사진으로 복약 시간표와 안내를 받을 수 있어요.</p>
              <Link to="/signup/profile" className={`${PRIMARY} mt-3 block text-center`}>
                다올 시작하기
              </Link>
            </section>
            <div className="grid grid-cols-2 gap-2">
              <button type="button" className="tap w-full py-2 text-[16px] text-ink-sub underline" onClick={() => void signOut()}>
                로그아웃
              </button>
              <button
                type="button"
                className="tap w-full py-2 text-[16px] text-[#c0502a] underline"
                onClick={() => {
                  setWithdrawError("");
                  setWithdrawing("confirm");
                }}
              >
                회원탈퇴
              </button>
            </div>
          </>
        )}
      </div>

      {ending && (
        <Modal title={`${ending.nickname}님과 연결을 끊을까요?`} onClose={() => !busy && setEnding(null)}>
          <p className="text-[16px] text-ink-sub">더 이상 {ending.nickname}님의 미복용 알림을 받지 않아요. 다시 연결하려면 새 초대 링크가 필요해요.</p>
          {ending.error && <ErrorText>{ending.error}</ErrorText>}
          <div className="mt-6 grid grid-cols-2 gap-2">
            <button onClick={() => setEnding(null)} disabled={busy} className="tap rounded-xl bg-[#efe9de] py-2 font-bold">
              그대로 둘래요
            </button>
            <button onClick={() => void end()} disabled={busy} className="tap rounded-xl bg-[#c0502a] py-2 font-bold text-white">
              {busy ? "끊는 중…" : "연결 끊기"}
            </button>
          </div>
        </Modal>
      )}
      {withdrawing && (
        <Modal title="정말 탈퇴할까요?" onClose={() => withdrawing === "confirm" && setWithdrawing(null)}>
          <p className="text-[16px] text-ink-sub">
            파트너 연결이 모두 끊겨 더 이상 알림을 받지 않아요. 30일 후 모든 기록이 삭제되고, 그동안 다시 가입할 수 없어요.
          </p>
          {withdrawError && <ErrorText>{withdrawError}</ErrorText>}
          <div className="mt-6 grid grid-cols-2 gap-2">
            <button onClick={() => setWithdrawing(null)} disabled={withdrawing === "busy"} className="tap rounded-xl bg-[#efe9de] py-2 font-bold">
              취소
            </button>
            <button onClick={() => void withdraw()} disabled={withdrawing === "busy"} className="tap rounded-xl bg-[#c0502a] py-2 font-bold text-white">
              {withdrawing === "busy" ? "처리 중…" : "탈퇴하기"}
            </button>
          </div>
        </Modal>
      )}
    </PartnerFrame>
  );
}
