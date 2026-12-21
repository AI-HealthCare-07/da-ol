import * as THREE from "three";
import { flowerLook } from "@/entities/flower";

// 홈 회전 약통 3D 장면 (시안 v16을 옮긴 것).
// 화면에 그리는 일만 합니다. 어떤 칸을 먹었는지, 지금 어느 칸인지는 React(HomePage)가 정해서 알려 줍니다.
//
// 구조: 뚜껑(고정, 앞쪽 창 하나, 가운데 흙) + 몸통(돌아감, 회차 칸 n개 + 다 먹은 날용 빈 판 1개)

export interface PillBoxState {
  slotDone: boolean[]; // 칸마다 다 먹었는지
  current: number; // 창 아래 칸. slotDone.length 이면 빈 판
  rotate: "advance" | "nearest"; // advance = 다음 칸으로 한 방향 회전, nearest = 가까운 쪽으로
  bloomed: boolean; // 그날 꽃이 피었는지 (서버 flower.bloomed)
  animateBloom: boolean; // 피어나는 애니메이션을 보일지. false면 핀 꽃을 바로 보여 줌 (방금 핀 just_bloomed일 때만 true)
  flowerCode: string | null; // 핀 꽃 종류(flower_types.code). 모양·색은 entities/flower, null이면 기본 꽃 (MED-023)
}

export interface PillBoxScene {
  setState: (s: PillBoxState) => void;
  onPress: (cb: () => void) => void;
  dispose: () => void;
}

// ---- 치수 ----
const R = 2.2;
const RIB = 0.16;
const R_HUB = 0.98;
const R_CELL = R - 0.02;
const WALL = 0.08;
const FLOOR_H = 0.14, BASE_H = 0.6, LID_H = 0.2, GAP = 0.03;
const FRONT = -Math.PI / 2;
const FLOWER_FULL = 0.95; // 다 핀 꽃 크기

const clay = (color: number) => new THREE.MeshStandardMaterial({ color, roughness: 1, metalness: 0 });

export function createPillBoxScene(container: HTMLElement, slotCount: number): PillBoxScene {
  const N = slotCount + 1;
  const DONE_INDEX = slotCount;
  const S = (Math.PI * 2) / N;
  const PETALS = N * Math.max(1, Math.round(11 / N)); // 칸 수의 배수 → 멈추면 뚜껑·몸통 꽃잎이 딱 맞음
  const centerOf = (k: number) => FRONT + k * S;
  const toXZ = (a: number, r: number): [number, number] => [Math.cos(a) * r, -Math.sin(a) * r];

  const disposables: { dispose: () => void }[] = [];
  const track = <T extends { dispose: () => void }>(x: T) => (disposables.push(x), x);
  const mat = (c: number) => track(clay(c));

  // ---- 장면 ----
  const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
  renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
  renderer.shadowMap.enabled = true;
  renderer.shadowMap.type = THREE.VSMShadowMap;
  renderer.domElement.style.display = "block";
  renderer.domElement.style.width = "100%";
  renderer.domElement.style.touchAction = "manipulation";
  renderer.domElement.style.cursor = "pointer";
  container.appendChild(renderer.domElement);

  const scene = new THREE.Scene();
  const camera = new THREE.PerspectiveCamera(30, 1, 0.1, 100);
  camera.position.set(0, 7.8, 6.8);
  camera.lookAt(0, 0.7, 0.25);

  scene.add(new THREE.HemisphereLight(0xffffff, 0xf3e3c6, 1.7));
  const sun = new THREE.DirectionalLight(0xfff6e8, 1.25);
  sun.position.set(-3, 8, 4);
  sun.castShadow = true;
  sun.shadow.mapSize.set(2048, 2048);
  Object.assign(sun.shadow.camera, { left: -4, right: 4, top: 4, bottom: -4 });
  sun.shadow.bias = -0.0005;
  sun.shadow.radius = 8;
  sun.shadow.blurSamples = 16;
  scene.add(sun);
  const ground = new THREE.Mesh(track(new THREE.CircleGeometry(7, 48)), track(new THREE.ShadowMaterial({ opacity: 0.12 })));
  ground.rotation.x = -Math.PI / 2;
  ground.receiveShadow = true;
  scene.add(ground);

  // ---- 도형 도우미 ----
  function petalShape(r: number) {
    const s = new THREE.Shape();
    const steps = PETALS * 8;
    for (let i = 0; i <= steps; i++) {
      const a = (i / steps) * Math.PI * 2;
      const rr = r + RIB * Math.sqrt(Math.abs(Math.cos((PETALS * a) / 2)));
      const x = Math.cos(a) * rr, y = Math.sin(a) * rr;
      if (i === 0) s.moveTo(x, y);
      else s.lineTo(x, y);
    }
    return s;
  }
  function cellPoints(center: number, rIn = R_HUB, rOut = R_CELL, wall = WALL) {
    const pts: THREE.Vector2[] = [];
    const a0 = center - S / 2, a1 = center + S / 2;
    const dOut = wall / 2 / rOut, dIn = wall / 2 / rIn;
    for (let i = 0; i <= 24; i++) {
      const a = a0 + dOut + ((a1 - dOut - (a0 + dOut)) * i) / 24;
      pts.push(new THREE.Vector2(Math.cos(a) * rOut, Math.sin(a) * rOut));
    }
    for (let i = 0; i <= 8; i++) {
      const a = a1 - dIn - ((a1 - dIn - (a0 + dIn)) * i) / 8;
      pts.push(new THREE.Vector2(Math.cos(a) * rIn, Math.sin(a) * rIn));
    }
    return pts;
  }
  const circlePath = (r: number) => new THREE.Path().absarc(0, 0, r, 0, Math.PI * 2, true);
  function extrude(shape: THREE.Shape, depth: number, bevel = 0.02, size = bevel) {
    const g = new THREE.ExtrudeGeometry(shape, {
      depth, bevelEnabled: bevel > 0, bevelThickness: bevel, bevelSize: size, bevelSegments: 6, curveSegments: 24,
    });
    g.rotateX(-Math.PI / 2);
    return track(g);
  }

  const shell = mat(0xf0dcbb);
  const lidMat = mat(0xfdf4e3);
  const inside = mat(0xefdcbc);

  // ---- 몸통 (돌아감) ----
  const base = new THREE.Group();
  scene.add(base);
  const floor = new THREE.Mesh(extrude(petalShape(R), FLOOR_H), shell);
  floor.castShadow = floor.receiveShadow = true;
  const floorTop = new THREE.Mesh(extrude(new THREE.Shape(circlePath(R - 0.1).getPoints(96)), 0.005, 0), inside);
  floorTop.position.y = FLOOR_H + 0.01;
  floorTop.receiveShadow = true;
  const wallShape = petalShape(R);
  for (let k = 0; k < N; k++) wallShape.holes.push(new THREE.Path(cellPoints(centerOf(k))));
  wallShape.holes.push(circlePath(R_HUB - 0.07));
  const walls = new THREE.Mesh(extrude(wallShape, BASE_H - FLOOR_H), shell);
  walls.position.y = FLOOR_H;
  walls.castShadow = walls.receiveShadow = true;
  const plate = new THREE.Mesh(
    extrude(new THREE.Shape(cellPoints(centerOf(DONE_INDEX), R_HUB + 0.02, R_CELL - 0.02, WALL + 0.04)), BASE_H - FLOOR_H - 0.12),
    shell,
  ); // 다 먹은 날 창을 막는 빈 판
  plate.position.y = FLOOR_H;
  plate.castShadow = plate.receiveShadow = true;
  base.add(floor, floorTop, walls, plate);

  // 칸마다 캡슐 하나 (웜그린·웜옐로우)
  const capGeo = track(new THREE.CapsuleGeometry(0.17, 0.3, 8, 20));
  const green = mat(0x8dbb78), yellow = mat(0xf4c24d);
  const pills = Array.from({ length: slotCount }, (_, k) => {
    const a = centerOf(k);
    const [x, z] = toXZ(a, (R_HUB + R_CELL) / 2 - 0.2);
    const m = new THREE.Group();
    const h1 = new THREE.Mesh(capGeo, green); h1.scale.set(1, 0.5, 1); h1.position.y = -0.1;
    const h2 = new THREE.Mesh(capGeo, yellow); h2.scale.set(1, 0.5, 1); h2.position.y = 0.1;
    m.add(h1, h2);
    m.rotation.set(Math.PI / 2, 0, -a + 0.55);
    m.traverse((o) => (o.castShadow = true));
    const holder = new THREE.Group();
    holder.position.set(x, FLOOR_H + 0.19, z);
    holder.add(m);
    base.add(holder);
    return holder;
  });

  // ---- 뚜껑 (고정) ----
  const lidShape = petalShape(R);
  lidShape.holes.push(new THREE.Path(cellPoints(FRONT, R_HUB + 0.01, R_CELL - 0.03, WALL + 0.02)));
  lidShape.holes.push(circlePath(R_HUB - 0.07));
  const lid = new THREE.Mesh(extrude(lidShape, LID_H, 0.06, 0.02), lidMat);
  lid.position.y = BASE_H + GAP;
  lid.castShadow = lid.receiveShadow = true;
  scene.add(lid);

  // ---- 가운데 흙 + 새싹·꽃 (고정) ----
  const SOIL_Y = FLOOR_H + 0.42;
  const soil = new THREE.Mesh(track(new THREE.CylinderGeometry(R_HUB - 0.08, R_HUB - 0.08, 0.06, 48)), mat(0x9c7354));
  soil.position.y = SOIL_Y;
  soil.receiveShadow = true;
  scene.add(soil);
  const lumpGeo = track(new THREE.SphereGeometry(1, 10, 8));
  const lumpA = mat(0x8a6447), lumpB = mat(0xad8463);
  for (let i = 0; i < 22; i++) {
    const a = Math.random() * Math.PI * 2, r = Math.random() * (R_HUB - 0.2);
    const [x, z] = toXZ(a, r);
    const lump = new THREE.Mesh(lumpGeo, i % 3 ? lumpA : lumpB);
    const size = 0.035 + Math.random() * 0.035;
    lump.scale.set(size, size * 0.6, size);
    lump.position.set(x, SOIL_Y + 0.035, z);
    scene.add(lump);
  }

  const plant = new THREE.Group();
  plant.position.set(0, SOIL_Y + 0.01, 0);
  plant.scale.setScalar(2.2);
  scene.add(plant);
  const leafGeo = track(new THREE.SphereGeometry(1, 20, 12));
  const leafMat = mat(0x8cc474);
  const sprout = new THREE.Group();
  const stem = new THREE.Mesh(track(new THREE.CylinderGeometry(0.04, 0.05, 0.38, 12)), leafMat);
  stem.position.y = 0.19;
  const leafL = new THREE.Mesh(leafGeo, leafMat);
  leafL.scale.set(0.19, 0.07, 0.12); leafL.position.set(-0.14, 0.34, 0); leafL.rotation.z = 0.45;
  const leafR = leafL.clone(); leafR.position.x = 0.14; leafR.rotation.z = -0.45;
  sprout.add(stem, leafL, leafR);
  sprout.traverse((o) => (o.castShadow = true));
  plant.add(sprout);
  // 꽃송이: 꽃 종류의 모양(entities/flower)대로 만듭니다. 바뀔 때만 새로 만들고, 재질은 종류마다 하나씩 둡니다.
  const flower = new THREE.Group();
  flower.position.y = 0.42;
  flower.scale.setScalar(0.001);
  plant.add(flower);
  const petalMat = mat(0xf9b4c4);
  const centerMat = mat(0xffd36e);
  const centerGeo = track(new THREE.SphereGeometry(0.08, 20, 14));
  let head: THREE.Group | null = null;
  let headCode: string | null | undefined; // 처음엔 undefined라 첫 setState에서 한 번 만듦
  let headTilt = 0.55; // 카메라 쪽으로 기울인 각도. 위로 벌어지는 튤립은 거의 세움

  function buildHead(code: string | null) {
    const look = flowerLook(code);
    petalMat.color.set(look.petal);
    centerMat.color.set(look.center);
    const g = new THREE.Group();
    if (look.shape === "cup") {
      // 튤립: 길쭉한 꽃잎 6장(안 3·밖 3)이 위로 서서 컵 모양으로 오므림
      for (let i = 0; i < 6; i++) {
        const outer = i % 2 === 1;
        const pivot = new THREE.Group();
        pivot.rotation.y = (i / 6) * Math.PI * 2;
        const p = new THREE.Mesh(leafGeo, petalMat);
        p.scale.set(outer ? 0.11 : 0.09, outer ? 0.2 : 0.22, 0.055);
        p.position.set(0, 0.15, outer ? 0.09 : 0.045);
        p.rotation.x = outer ? 0.4 : 0.12; // 바깥 꽃잎은 위쪽이 벌어져 컵 입구가 보임
        pivot.add(p);
        g.add(pivot);
      }
      headTilt = 0.12;
    } else {
      // 데이지·해바라기(둥근 꽃잎), 포인세티아(뾰족한 꽃잎): 가운데 + 둘레 꽃잎을 납작하게 펼침
      const pointed = look.shape === "pointed";
      const n = look.petals;
      const center = new THREE.Mesh(centerGeo, centerMat);
      if (look.center !== look.petal && n >= 10) center.scale.setScalar(1.35); // 해바라기는 가운데가 큼
      g.add(center);
      const ring = n >= 10 ? 0.19 : 0.14;
      for (let i = 0; i < n; i++) {
        const p = new THREE.Mesh(leafGeo, petalMat);
        const a = (i / n) * Math.PI * 2;
        if (pointed) p.scale.set(0.17, 0.035, 0.055);
        else if (n >= 10) p.scale.set(0.1, 0.04, 0.045);
        else p.scale.set(0.12, 0.06, 0.08);
        const r = pointed ? 0.17 : ring;
        p.position.set(Math.cos(a) * r, 0, Math.sin(a) * r);
        p.rotation.y = -a;
        g.add(p);
      }
      headTilt = 0.55;
    }
    g.traverse((o) => (o.castShadow = true));
    return g;
  }

  function setFlower(code: string | null) {
    if (code === headCode) return;
    headCode = code;
    if (head) flower.remove(head);
    head = buildHead(code);
    flower.add(head);
  }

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
  let first = true;

  function setState(next: PillBoxState) {
    if (first) {
      rotTarget = -next.current * S;
      base.rotation.y = rotTarget;
      first = false;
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
    if (next.bloomed && !next.animateBloom) flower.scale.setScalar(FLOWER_FULL); // 이미 핀 꽃은 애니메이션 없이
    setFlower(next.flowerCode);
    shown = next.current;
    state = next;
    moving = true; // 가만히 있던 중이면 다음 프레임부터 바로 매 프레임 그리기
  }

  let pressCb: () => void = () => {};
  const onClick = () => pressCb();
  renderer.domElement.addEventListener("click", onClick);

  // ---- 크기 ----
  const resize = () => {
    const w = container.clientWidth;
    const h = Math.round(w * 0.9);
    renderer.setSize(w, h, false);
    renderer.domElement.style.height = `${h}px`;
    camera.aspect = w / h;
    camera.updateProjectionMatrix();
    renderer.render(scene, camera); // setSize()가 캔버스를 비워서, 가만히 있을 때 다음 그리기 전까지 빈 화면이 되지 않게
  };
  const ro = new ResizeObserver(resize);
  ro.observe(container);
  resize();

  // ---- 그리기 ----
  // 회전·약 사라짐·꽃 피기가 진행 중이면 매 프레임, 가만히 있을 때(새싹 흔들림·꽃 회전만)는 초당 30번.
  // 약통이 화면 밖이면 멈춤. 다른 탭에서는 브라우저가 requestAnimationFrame을 멈춤 (#76 측정)
  const IDLE_FRAME_MS = 1000 / 30;
  const near = (a: number, b: number) => Math.abs(a - b) < 1e-3;
  // 다가가는 비율(0.08 등)은 60Hz 한 프레임 기준. 지난 프레임과의 시간 차로 바꿔서 120Hz 화면에서도 같은 속도로 움직임.
  // 화면 밖에서 돌아온 직후처럼 시간 차가 크면 100ms로 잘라 한 번에 끝나 버리지 않게 함
  const FRAME_60_MS = 1000 / 60;
  let raf = 0;
  let last = 0;
  let moving = true;
  const t0 = performance.now();
  const tick = (now: number) => {
    raf = requestAnimationFrame(tick);
    if (!moving && now - last < IDLE_FRAME_MS - 1) return; // 60Hz 화면이면 한 프레임 건너뜀
    const frames = last ? Math.min(now - last, 100) / FRAME_60_MS : 1;
    const ease = (k: number) => 1 - (1 - k) ** frames;
    last = now;
    const t = (now - t0) / 1000;
    base.rotation.y += (rotTarget - base.rotation.y) * ease(0.08);
    moving = !near(base.rotation.y, rotTarget);
    pills.forEach((h, k) => {
      const target = state.slotDone[k] ? 0.001 : 1;
      const s = h.scale.x + (target - h.scale.x) * ease(0.18);
      h.scale.setScalar(s);
      h.position.y = FLOOR_H + 0.19 + (1 - s) * 0.4; // 사라질 때 살짝 떠오름
      if (!near(s, target)) moving = true;
    });
    const flowerTarget = state.bloomed ? FLOWER_FULL : 0.001;
    const fs = flower.scale.x + (flowerTarget - flower.scale.x) * ease(0.1);
    flower.scale.setScalar(fs);
    if (!near(fs, flowerTarget)) moving = true;
    // 줄기와 꽃이 같이 양옆으로 살랑임(돌지 않음). 꽃은 줄기 끝을 따라가고 조금 더 흔들림
    const sway = Math.sin(t * 1.5) * 0.04;
    sprout.rotation.z = sway;
    flower.position.x = -Math.sin(sway) * 0.42;
    flower.rotation.set(headTilt, 0, sway * 2.5);
    renderer.render(scene, camera);
  };
  const io = new IntersectionObserver(([e]) => {
    if (e.isIntersecting && !raf) raf = requestAnimationFrame(tick);
    if (!e.isIntersecting) {
      cancelAnimationFrame(raf);
      raf = 0;
    }
  });
  io.observe(renderer.domElement);

  return {
    setState,
    onPress: (cb) => {
      pressCb = cb;
    },
    dispose: () => {
      cancelAnimationFrame(raf);
      io.disconnect();
      ro.disconnect();
      renderer.domElement.removeEventListener("click", onClick);
      disposables.forEach((d) => d.dispose());
      renderer.dispose();
      // dispose()만으로는 WebGL 컨텍스트가 바로 풀리지 않아, 홈↔다른 탭을 16번쯤 오가면
      // 크롬이 "Too many active WebGL contexts"로 가장 오래된 컨텍스트를 끊음(#76 측정). 직접 반납합니다.
      renderer.forceContextLoss();
      renderer.domElement.remove();
    },
  };
}
