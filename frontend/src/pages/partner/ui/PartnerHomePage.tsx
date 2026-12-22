import { useCallback, useEffect, useState } from "react";
import { Link, useLocation } from "react-router";
import { useAuth } from "@/app/providers/AuthProvider";
import { ApiError } from "@/shared/api/client";
import { endPartnerLink, getPartnerLinks } from "@/shared/api/partner";
import type { PartnerLinksResponse } from "@/shared/api/types";
import { CARD, ErrorText, Modal, PartnerFrame, PRIMARY, SECONDARY } from "./parts";

// 파트너 화면 /partner (2차, REQ-NOTI-006). 카카오톡 알림의 [다올 열기]가 여는 곳
// 내가 챙기는 회원과 [연결 끊기]만 보여 줍니다. 회원의 복용 기록·통계는 보여 주지 않습니다(NFR-018).

export default function PartnerHomePage() {
  const { me, signOut } = useAuth();
  const loc = useLocation();
  const justLinked = (loc.state as { justLinked?: string } | null)?.justLinked;
  const [links, setLinks] = useState<PartnerLinksResponse | null>(null);
  const [loadError, setLoadError] = useState("");
  const [ending, setEnding] = useState<{ id: number; nickname: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const load = useCallback(() => {
    getPartnerLinks()
      .then((res) => {
        setLinks(res);
        setLoadError("");
      })
      .catch(() => setLoadError("연결 정보를 불러오지 못했어요. 잠시 후 다시 열어 주세요"));
  }, []);
  useEffect(load, [load]);

  const end = async () => {
    if (!ending) return;
    setBusy(true);
    setError("");
    try {
      await endPartnerLink(ending.id);
      setEnding(null);
      load();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "연결을 끊지 못했어요. 다시 시도해 주세요");
    } finally {
      setBusy(false);
    }
  };

  return (
    <PartnerFrame>
      {justLinked && (
        <section className="rounded-2xl bg-leaf p-5 text-white" role="status">
          <p className="text-lg font-bold">{justLinked}님과 연결되었어요</p>
          <p className="mt-1 text-[16px]">이제 {justLinked}님이 약을 깜빡하면 카카오톡으로 알려 드려요.</p>
        </section>
      )}

      {loadError && <ErrorText>{loadError}</ErrorText>}
      {!links && !loadError && <p className="text-ink-sub">불러오는 중이에요…</p>}
      {links && links.as_partner.length === 0 && (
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
          <button type="button" className={`${SECONDARY} mt-4`} onClick={() => setEnding({ id: l.partner_link_id, nickname: l.member_nickname })}>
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
            <button type="button" className="tap w-full py-2 text-[16px] text-ink-sub underline" onClick={() => void signOut()}>
              로그아웃
            </button>
          </>
        )}
      </div>

      {ending && (
        <Modal title={`${ending.nickname}님과 연결을 끊을까요?`} onClose={() => setEnding(null)}>
          <p className="text-[16px] text-ink-sub">더 이상 {ending.nickname}님의 미복용 알림을 받지 않아요. 다시 연결하려면 새 초대 링크가 필요해요.</p>
          {error && <ErrorText>{error}</ErrorText>}
          <div className="mt-6 grid grid-cols-2 gap-2">
            <button onClick={() => setEnding(null)} className="tap rounded-xl bg-[#efe9de] py-2 font-bold">
              그대로 둘래요
            </button>
            <button onClick={() => void end()} disabled={busy} className="tap rounded-xl bg-[#c0502a] py-2 font-bold text-white">
              {busy ? "끊는 중…" : "연결 끊기"}
            </button>
          </div>
        </Modal>
      )}
    </PartnerFrame>
  );
}
