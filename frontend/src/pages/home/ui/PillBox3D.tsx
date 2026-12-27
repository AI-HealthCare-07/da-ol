import { useEffect, useMemo, useRef, useState } from "react";
import type { PillBoxScene, PillBoxState } from "./pillboxScene";
import modelUrl from "../assets/daol-pillbox.glb?url";
import sprout from "../assets/sprout.webp";
import empty from "../assets/empty.webp";
import daisy from "../assets/daisy.webp";
import tulip from "../assets/tulip.webp";
import sunflower from "../assets/sunflower.webp";
import poinsettia from "../assets/poinsettia.webp";

interface Props extends PillBoxState {
  label: string;
}

const flowers = new Map(Object.entries({ daisy, tulip, sunflower, poinsettia }));
let modelRequest: Promise<ArrayBuffer> | undefined;

// 홈 재진입 시 파일만 재사용하고, 복약 상태와 WebGL 장면은 매번 새로 만든다.
function loadModel() {
  modelRequest ??= fetch(modelUrl).then((response) => {
    if (!response.ok) throw new Error("약통 모델 요청 실패");
    return response.arrayBuffer();
  }).catch((error) => {
    modelRequest = undefined;
    throw error;
  });
  return modelRequest;
}

// 회차 수가 바뀌면 HomePage의 key로 미리보기와 장면을 함께 초기화한다.
export default function PillBox3D({ label, slotDone, current, rotate, bloomed, animateBloom, flowerCode }: Props) {
  const state = useMemo(
    () => ({ slotDone, current, rotate, bloomed, animateBloom, flowerCode }),
    [slotDone, current, rotate, bloomed, animateBloom, flowerCode],
  );
  const boxRef = useRef<HTMLDivElement>(null);
  const sceneRef = useRef<PillBoxScene | null>(null);
  const latest = useRef(state);
  const [status, setStatus] = useState<"loading" | "ready" | "error">("loading");
  const slotCount = slotDone.length;
  const preview = bloomed
    ? flowers.get(flowerCode ?? "daisy") ?? daisy
    : (current === slotCount || slotDone[current]) ? empty : sprout;

  useEffect(() => {
    latest.current = state;
    sceneRef.current?.setState(state);
  }, [state]);

  useEffect(() => {
    let cancelled = false;
    Promise.all([import("./pillboxScene"), loadModel()])
      .then(([{ createPillBoxScene }, data]) => {
        if (cancelled || !boxRef.current) return;
        const scene = createPillBoxScene(boxRef.current, slotCount, data, (result) => {
          if (result === "error") modelRequest = undefined;
          setStatus(result);
        });
        sceneRef.current = scene;
        scene.setState(latest.current);
      })
      .catch(() => {
        if (!cancelled) setStatus("error");
      });
    return () => {
      cancelled = true;
      sceneRef.current?.dispose();
      sceneRef.current = null;
    };
  }, [slotCount]);

  return (
    <div className="relative h-full w-full">
      <div role="img" aria-label={label} className="absolute inset-0">
        {status !== "ready" && (
          <img src={preview} alt="" fetchPriority="high" className="absolute inset-0 w-full" />
        )}
        <div ref={boxRef} className={status === "ready" ? "" : "opacity-0"} />
      </div>
      {status === "error" && (
        <p role="status" className="absolute inset-x-0 bottom-0 text-center text-sm text-ink-sub">
          3D 약통을 불러오지 못해 이미지로 표시해요.
        </p>
      )}
    </div>
  );
}
