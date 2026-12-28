import { GLTFLoader } from "three/examples/jsm/loaders/GLTFLoader.js";
import { MeshoptDecoder } from "three/examples/jsm/libs/meshopt_decoder.module.js";
import * as THREE from "three";
import { flowerLook } from "@/entities/flower";

// Blender 원본의 정면 창은 고정하고 회차별 속통만 회전한다.
// 복약 여부와 개화 시점은 HomePage가 결정한다.

export interface PillBoxState {
  slotDone: boolean[]; // 칸마다 다 먹었는지
  current: number; // 창 아래 칸. slotDone.length 이면 빈 판
  rotate: "advance" | "nearest"; // advance = 다음 칸으로 한 방향 회전, nearest = 가까운 쪽으로
  bloomed: boolean; // 그날 꽃이 피었는지 (서버 flower.bloomed)
  flowerCode: string | null;
  animateBloom: boolean; // 피어나는 애니메이션을 보일지. false면 핀 꽃을 바로 보여 줌 (방금 핀 just_bloomed일 때만 true)
}

export interface PillBoxScene {
  setState: (s: PillBoxState) => void;
  dispose: () => void;
}

// Blender 원본은 회차 4칸 + 빈 판 1칸이며, 각도는 앞쪽(+Z)이 0이다.
const MODEL_STEP = (2 * Math.PI) / 5;
const LEAF_SCALE = 0.75;
const lerp = THREE.MathUtils.lerp;

// GLB의 구운 텍스처에서 잎과 줄기가 맞닿던 부분은 검은 여백이다.
// 흔들리거나 자라면서 드러나는 부분만 잎의 그늘색으로 채운다.
function softenPlantSeams(material: THREE.MeshBasicMaterial) {
  material.onBeforeCompile = (shader) => {
    shader.uniforms.plantShade = { value: new THREE.Color(0x939a36) };
    shader.fragmentShader = `uniform vec3 plantShade;\n${shader.fragmentShader}`.replace(
      "#include <map_fragment>",
      `#include <map_fragment>
       diffuseColor.rgb = max(diffuseColor.rgb, plantShade);`,
    );
  };
}

export function createPillBoxScene(
  container: HTMLElement,
  slotCount: number,
  modelData: ArrayBuffer,
  onStatus: (status: "ready" | "error") => void,
): PillBoxScene {
  const N = slotCount + 1;
  const S = (Math.PI * 2) / N;
  const frontLimit = Math.cos(S / 2);
  const disposables: { dispose: () => void }[] = [];
  const track = <T extends { dispose: () => void }>(x: T) => (disposables.push(x), x);
  // ---- 장면 ----
  const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
  renderer.shadowMap.enabled = true;
  renderer.shadowMap.type = THREE.VSMShadowMap;
  renderer.domElement.style.display = "block";
  renderer.domElement.style.width = "100%";
  renderer.domElement.style.touchAction = "manipulation";
  container.appendChild(renderer.domElement);

  const scene = new THREE.Scene();
  // Blender 정사영 카메라와 같은 폭·시선 방향
  const camera = new THREE.OrthographicCamera(-2.725, 2.725, 2.45, -2.45, 0.1, 100);
  camera.position.set(0, 5.62, 10);
  camera.lookAt(0, 1.18, 0);

  // 고정 외형에는 Blender 렌더가 구워져 있다. 움직이는 부품만 백색광으로 비춘다.
  scene.add(new THREE.HemisphereLight(0xffffff, 0xffffff, 1.58));
  const sun = new THREE.DirectionalLight(0xffffff, 1.22);
  sun.position.set(-3, 8, 4);
  sun.castShadow = true;
  sun.shadow.mapSize.set(2048, 2048);
  Object.assign(sun.shadow.camera, { left: -4, right: 4, top: 4, bottom: -4 });
  sun.shadow.bias = -0.0005;
  sun.shadow.intensity = 0.28;
  sun.shadow.radius = 32;
  sun.shadow.blurSamples = 16;
  scene.add(sun);
  const fill = new THREE.DirectionalLight(0xffffff, 0.38); // 앞면(하판 옆·꽃)이 어둡지 않게 카메라 쪽에서 비추는 약한 빛
  fill.position.set(1, 3, 8);
  scene.add(fill);
  const ground = new THREE.Mesh(track(new THREE.CircleGeometry(7, 48)), track(new THREE.ShadowMaterial({ opacity: 0.035 })));
  ground.rotation.x = -Math.PI / 2;
  ground.receiveShadow = true;
  scene.add(ground);

  const base = new THREE.Group();
  scene.add(base);
  const pills: THREE.Object3D[] = [];

  // ---- 상태 ----
  let state: PillBoxState = {
    slotDone: Array(slotCount).fill(false),
    current: 0,
    rotate: "nearest",
    bloomed: false,
    animateBloom: false,
    flowerCode: null,
  };
  let shown = 0; // 지금 창 아래에 있는 칸
  let rotTarget = 0;
  const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)");
  let bloom = 0; // 0 = 새싹, 1 = 다 핀 꽃

  let disposed = false;
  let updatePlant: ((progress: number, time: number) => void) | undefined;
  let blank: THREE.Object3D | undefined;
  let presented = false;
  function showLoadError() {
    if (!disposed) onStatus("error");
  }

  const leafMaterials = new Set<THREE.MeshBasicMaterial>();
  const textures = new Set<THREE.Texture>();
  const loader = new GLTFLoader().setMeshoptDecoder(MeshoptDecoder);
  loader.parse(modelData, "", ({ scene: model }) => {
    model.traverse((node) => {
      if (!(node instanceof THREE.Mesh)) return;
      node.castShadow = node.receiveShadow = true;
      const materials = Array.isArray(node.material) ? node.material : [node.material];
      for (const material of materials) {
        if (material instanceof THREE.MeshBasicMaterial && (material.name === "BakedSprout" || material.name === "BakedStem")) {
          softenPlantSeams(material);
          if (material.name === "BakedSprout") leafMaterials.add(material);
        }
        const map = material.map;
        if (map instanceof THREE.Texture && !textures.has(map)) {
          textures.add(map);
          if (disposed) map.dispose();
          else track(map);
        }
      }
      for (const resource of [node.geometry, ...materials]) {
        if (disposed) resource.dispose();
        else track(resource);
      }
    });
    if (disposed) return;
    const sprout = model.getObjectByName("Sprout");
    const daisy = model.getObjectByName("Daisy");
    const stalk = sprout?.getObjectByName("Stem");
    const drum = model.getObjectByName("Drum");
    const capsule = drum?.getObjectByName("Capsule");
    const divider = drum?.getObjectByName("Divider");
    blank = drum?.getObjectByName("BlankPlate");
    if (!sprout || !daisy || !stalk || !drum || !capsule || !divider || !blank) return showLoadError();

    scene.add(model);
    base.add(drum);
    // GLB의 바닥과 빈 판은 그대로 두고, 원본 칸막이와 캡슐을 회차 간격으로 배치한다.
    drum.remove(capsule, ...drum.children.filter((part) => part.name.startsWith("Divider")));
    blank.rotation.y = MODEL_STEP - S;
    for (let k = 0; k < N; k++) {
      const wall = divider.clone();
      wall.rotation.y = (k + 0.5) * S - MODEL_STEP / 2;
      drum.add(wall);
      if (k === slotCount) continue;
      const cell = new THREE.Group();
      cell.rotation.y = k * S;
      const pill = capsule.clone();
      pill.scale.setScalar(state.slotDone[k] ? 0.001 : 1);
      pills.push(pill);
      cell.add(pill);
      drum.add(cell);
    }

    // 잎의 회전축을 줄기와 만나는 위치로 옮긴다. 줄기는 고정하고 개화 후 꽃과 잎은 함께 흔들린다.
    const pivots = sprout.children.filter((part) => part.name.startsWith("Leaf")).map((leaf) => {
      const pivot = new THREE.Group();
      pivot.position.y = 2.24;
      leaf.position.y -= pivot.position.y;
      sprout.add(pivot);
      pivot.add(leaf);
      return pivot;
    });
    const bloomCenter = daisy.position.clone();
    // 상점에서 고른 꽃은 다음 개화 때 서버가 보내는 코드로 표시한다.
    const tulip = model.getObjectByName("Tulip");
    const sunflower = model.getObjectByName("Sunflower");
    const blossom = new THREE.Group();
    blossom.position.copy(daisy.position);
    blossom.quaternion.copy(daisy.quaternion);
    model.add(blossom);
    const heads = new Map<string, THREE.Object3D>();
    for (const head of [daisy, tulip, sunflower]) {
      if (!head) continue;
      head.position.set(0, 0, 0);
      head.quaternion.identity();
      head.scale.setScalar(1);
      head.visible = false;
      blossom.add(head);
      heads.set(head.name.toLowerCase(), head);
    }

    // 포인세티아는 기존 상점의 색상·꽃잎 수를 사용한다.
    function createPoinsettia() {
      const code = "poinsettia";
      const look = flowerLook(code);
      const head = new THREE.Group();
      const geo = track(new THREE.SphereGeometry(1, 24, 16));
      const petals = track(new THREE.MeshStandardMaterial({ color: look.petal, roughness: 0.9 }));
      const center = new THREE.Mesh(geo, track(new THREE.MeshStandardMaterial({ color: look.center })));
      const radius = 0.14;
      center.scale.set(radius, radius, 0.11);
      center.position.z = 0.09;
      head.add(center);
      for (let i = 0; i < look.petals; i++) {
        const angle = i * Math.PI * 2 / look.petals;
        const petal = new THREE.Mesh(geo, petals);
        petal.scale.set(0.32, 0.11, 0.09);
        const ring = 0.26;
        petal.position.set(Math.cos(angle) * ring, Math.sin(angle) * ring, 0);
        petal.rotation.z = angle;
        head.add(petal);
      }
      blossom.add(head);
      heads.set(code, head);
      return head;
    }

    let activeHead = daisy;
    const restRotation = blossom.quaternion.clone();
    const axis = new THREE.Vector3(0, 0, 1);
    updatePlant = (progress, time) => {
      const breeze = reducedMotion.matches ? 0 : 0.055 * Math.sin(time * 1.65) + 0.015 * Math.sin(time * 2.7);
      const code = state.flowerCode ?? "daisy";
      // 해바라기는 개화하면서 삼면도에 맞춰 잎이 낮고 넓게 펼쳐진다.
      const spread = code === "sunflower" ? progress : 0;
      leafMaterials.forEach((material) => {
        material.color.setRGB(1 - 0.18 * spread, 1, 1 + 0.08 * spread);
      });
      stalk.scale.y = lerp(0.39, 0.59, progress);
      stalk.position.y = lerp(2.04, 2.20, progress);
      pivots.forEach((pivot, i) => {
        const size = lerp(LEAF_SCALE, 0.5, progress);
        pivot.scale.set(size, size - 0.08 * spread, size);
        pivot.position.y = lerp(2.24, 1.98, progress) - 0.02 * spread;
        const flutter = reducedMotion.matches ? 0 : 0.055 * Math.sin(time * 1.65 + i * 0.65) + 0.015 * Math.sin(time * 2.7);
        pivot.rotation.z = lerp(flutter, breeze, progress);
      });
      const head = heads.get(code) ?? (code === "poinsettia" ? createPoinsettia() : daisy);
      if (activeHead !== head) {
        activeHead.visible = false;
        activeHead = head;
      }
      activeHead.visible = true;
      blossom.quaternion.setFromAxisAngle(axis, breeze * progress).multiply(restRotation);
      // 줄기 끝에서 시작해 꽃송이가 커지는 만큼만 완전히 핀 위치로 이동한다.
      const opening = THREE.MathUtils.smoothstep(progress, 0.16, 1);
      const stemTip = sprout.position.y + stalk.position.y + stalk.scale.y;
      blossom.position.y = lerp(stemTip, bloomCenter.y, opening);
      blossom.position.z = bloomCenter.z * opening;
      blossom.position.x = -0.35 * Math.sin(breeze) * opening;
      blossom.scale.setScalar(Math.max(opening, 0.001));
      blossom.visible = opening > 0.01;
    };
    invalidate();
  }, showLoadError);

  function setState(next: PillBoxState) {
    if (!presented) {
      rotTarget = -next.current * S;
      base.rotation.y = rotTarget;
    } else if (next.current !== shown) {
      if (next.rotate === "advance") {
        const steps = (next.current - shown + N) % N || N;
        rotTarget -= steps * S;
      } else {
        let t = -next.current * S;
        while (t - base.rotation.y > Math.PI) t -= Math.PI * 2;
        while (t - base.rotation.y < -Math.PI) t += Math.PI * 2;
        rotTarget = t;
      }
    }
    // 로딩 중 바뀐 상태는 미리보기와 같은 모습에서 시작한다.
    if (!presented) bloom = next.bloomed ? 1 : 0;
    else if (next.bloomed && !next.animateBloom) bloom = 1;
    shown = next.current;
    state = next;
    invalidate();
  }

  // ---- 크기 ----
  const resize = () => {
    const w = container.clientWidth;
    const h = Math.round(w * 0.9);
    // 모바일은 추가 렌더링 폭을 1200px로 제한하되 기존 해상도는 유지한다.
    const baseRatio = Math.min(window.devicePixelRatio, 2);
    const ratio = window.matchMedia("(min-width: 64rem)").matches
      ? 3
      : Math.max(baseRatio, Math.min(3, 1200 / Math.max(w, 1)));
    renderer.setDrawingBufferSize(w, h, ratio);
    renderer.domElement.style.height = `${h}px`;
    if (!w) return;
    camera.top = camera.right * h / w;
    camera.bottom = -camera.top;
    camera.updateProjectionMatrix();
    if (presented) renderer.render(scene, camera); // 버퍼 크기를 바꾼 직후 빈 화면이 보이지 않도록 다시 그린다.
  };
  const ro = new ResizeObserver(resize);
  ro.observe(container);
  resize();

  // ---- 그리기 ----
  // 회전·약 사라짐·꽃 피기가 진행 중이면 매 프레임, 가만히 있을 때(꽃과 잎 흔들림만)는 초당 30번.
  // 약통이 화면 밖이면 멈춤. 다른 탭에서는 브라우저가 requestAnimationFrame을 멈춤 (#76 측정)
  const IDLE_FRAME_MS = 1000 / 30;
  const near = (a: number, b: number) => Math.abs(a - b) < 1e-3;
  // 다가가는 비율(0.08 등)은 60Hz 한 프레임 기준. 지난 프레임과의 시간 차로 바꿔서 120Hz 화면에서도 같은 속도로 움직임.
  // 화면 밖에서 돌아온 직후처럼 시간 차가 크면 100ms로 잘라 한 번에 끝나 버리지 않게 함
  const FRAME_60_MS = 1000 / 60;
  let visible = false;
  let raf = 0;
  // 동작 줄이기에서는 상태·모델·환경 설정이 바뀔 때만 최종 장면을 그린다.
  function invalidate() {
    moving = true;
    if (updatePlant && visible && !raf && !disposed) raf = requestAnimationFrame(tick);
  }
  let last = 0;
  let moving = true;
  const t0 = performance.now();
  const tick = (now: number) => {
    const reduced = reducedMotion.matches;
    raf = reduced ? 0 : requestAnimationFrame(tick);
    if (!reduced && !moving && now - last < IDLE_FRAME_MS - 1) return; // 60Hz 화면이면 한 프레임 건너뜀
    const frames = last ? Math.min(now - last, 100) / FRAME_60_MS : 1;
    const ease = (k: number) => reduced ? 1 : 1 - (1 - k) ** frames;
    last = now;
    const t = (now - t0) / 1000;
    base.rotation.y += (rotTarget - base.rotation.y) * ease(0.08);
    moving = !near(base.rotation.y, rotTarget);
    pills.forEach((h, k) => {
      const target = state.slotDone[k] ? 0.001 : 1;
      const s = presented ? h.scale.x + (target - h.scale.x) * ease(0.18) : target;
      h.scale.setScalar(s);
      // 고정 창보다 칸이 좁은 날에도 옆 회차의 약은 노출하지 않는다.
      h.visible = N <= 8 || Math.cos(base.rotation.y + k * S) > frontLimit;
      if (!near(s, target)) moving = true;
    });
    const bloomTarget = state.bloomed ? 1 : 0;
    // 줄기와 잎이 먼저 자라고 꽃은 뒤따라 펼쳐진다. 취소 시에도 현재 위치에서 이어진다.
    bloom = THREE.MathUtils.damp(bloom, bloomTarget, 6, frames / 60);
    if (reduced || near(bloom, bloomTarget)) bloom = bloomTarget;
    if (!near(bloom, bloomTarget)) moving = true;
    if (blank) blank.visible = N <= 6 || Math.cos(base.rotation.y - S) > frontLimit;
    updatePlant?.(bloom, t);
    renderer.render(scene, camera);
    if (!presented && renderer.domElement.width > 0 && !renderer.getContext().isContextLost()) {
      presented = true;
      onStatus("ready");
    }
  };
  const io = new IntersectionObserver(([e]) => {
    visible = e.isIntersecting;
    if (visible) invalidate();
    else {
      cancelAnimationFrame(raf);
      raf = 0;
    }
  });
  reducedMotion.addEventListener("change", invalidate);
  io.observe(renderer.domElement);

  return {
    setState,
    dispose: () => {
      disposed = true;
      cancelAnimationFrame(raf);
      reducedMotion.removeEventListener("change", invalidate);
      io.disconnect();
      ro.disconnect();
      disposables.forEach((d) => d.dispose());
      renderer.dispose();
      // dispose()만으로는 WebGL 컨텍스트가 바로 풀리지 않아, 홈↔다른 탭을 16번쯤 오가면
      // 크롬이 "Too many active WebGL contexts"로 가장 오래된 컨텍스트를 끊음(#76 측정). 직접 반납합니다.
      renderer.forceContextLoss();
      renderer.domElement.remove();
    },
  };
}
