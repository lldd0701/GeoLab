import * as THREE from 'three';
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js';
import { useStore } from '../store';
import type { ContextInfo, DrillholeTrajectoriesResponse } from '../types';
import { apiGet, fetchBinary } from '../api';
import { DrillholeLayer } from './layers/DrillholeLayer';
import { MeshLayer } from './layers/MeshLayer';
import { BlockModelLayer } from './layers/BlockModelLayer';
import { parseBlockBinary, type BlockArraysView, type BlockFilter } from './blockUtils';

export interface EngineCallbacks {
  onPickHole: (holeId: string) => void;
  onPickBlock: (blockId: string, dataset: string) => void;
  onPickObject: (objectId: string) => void;
  onHover: (info: { x: number; y: number; text: string } | null) => void;
  onBoxSelect: (ids: string[], active: boolean) => void;
  onCameraInfo?: (info: { scaleLabel: string; scalePx: number; cameraPosWorld: number[]; targetWorld: number[]; azimuth: number; colorRange?: [number, number] }) => void;
}

interface DiffItem { x: number; y: number; z: number; sx: number; sy: number; sz: number; color: string; id: string }

export class ThreeEngine {
  container: HTMLElement;
  labelContainer: HTMLElement;
  renderer: THREE.WebGLRenderer;
  scene = new THREE.Scene();
  camera: THREE.PerspectiveCamera | THREE.OrthographicCamera;
  controls: OrbitControls;
  callbacks: EngineCallbacks;

  private meshes = new Map<string, MeshLayer>();
  private dhLayers = new Map<string, DrillholeLayer>();
  private dhDataCache = new Map<string, DrillholeTrajectoriesResponse>();
  private dhKeys = new Map<string, string>();
  private blockLocal = new BlockModelLayer();
  private blockEmas = new BlockModelLayer();
  private blockCache = new Map<string, { view: BlockArraysView; ids: string[] }>();
  private blockKeys = { local: '', emas: '' };
  private diffMesh: THREE.InstancedMesh | null = null;
  private porOverlay: THREE.LineSegments | null = null;

  private gridHelper: THREE.GridHelper;
  private axesGroup = new THREE.Group();
  private selectionBox: THREE.Mesh;
  private clipPlane = new THREE.Plane(new THREE.Vector3(0, 0, 1), 0);
  private clipPlane2 = new THREE.Plane(new THREE.Vector3(0, 0, -1), 0);
  private useClip2 = false;

  private unsubscribe: () => void;
  private raf = 0;
  private disposed = false;
  private needsRender = true;
  private lastFilterKey = '';
  private lastBlockKey = '';
  private lastObjectsSig = '';
  private lastContext = '';
  private lastOriginKey = '';
  private autoRotate = false;
  private benchmarkRunning = false;

  private pointerDown = { x: 0, y: 0, button: 0, t: 0 };
  private boxStart: { x: number; y: number } | null = null;
  private hoverPending: { x: number; y: number } | null = null;
  private lastHoverTime = 0;
  private tween: { t0: number; fromPos: THREE.Vector3; toPos: THREE.Vector3; fromTarget: THREE.Vector3; toTarget: THREE.Vector3; dur: number } | null = null;

  private frameTimes: number[] = [];
  private lastPerfEmit = performance.now();
  private lastFrameAt = performance.now();
  private fpsAccumFrames = 0;
  private fpsWindowStart = performance.now();

  constructor(container: HTMLElement, labelContainer: HTMLElement, callbacks: EngineCallbacks) {
    this.container = container;
    this.labelContainer = labelContainer;
    this.callbacks = callbacks;

    this.renderer = new THREE.WebGLRenderer({ antialias: true, preserveDrawingBuffer: true, powerPreference: 'high-performance' });
    this.renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    this.renderer.localClippingEnabled = true;
    this.renderer.outputColorSpace = THREE.SRGBColorSpace;
    this.renderer.toneMapping = THREE.ACESFilmicToneMapping;
    this.renderer.toneMappingExposure = 1.05;
    this.renderer.domElement.className = 'viewport-canvas';
    container.appendChild(this.renderer.domElement);

    this.camera = new THREE.PerspectiveCamera(42, 1, 0.5, 2000000);
    this.camera.up.set(0, 0, 1);
    this.camera.position.set(600, -700, 600);

    this.controls = new OrbitControls(this.camera, this.renderer.domElement);
    this.controls.enableDamping = true;
    this.controls.dampingFactor = 0.12;
    this.controls.screenSpacePanning = true;
    this.controls.addEventListener('change', () => { this.needsRender = true; });

    const hemi = new THREE.HemisphereLight(0xffffff, 0x3a4656, 0.95);
    this.scene.add(hemi);
    const dir1 = new THREE.DirectionalLight(0xffffff, 1.45);
    dir1.position.set(1, -1.2, 2.2);
    this.scene.add(dir1);
    const dir2 = new THREE.DirectionalLight(0xaaccff, 0.4);
    dir2.position.set(-1.5, 1.0, 0.8);
    this.scene.add(dir2);

    this.gridHelper = new THREE.GridHelper(1200, 24, 0x4a5868, 0x2a3340);
    (this.gridHelper.material as THREE.Material).transparent = true;
    (this.gridHelper.material as THREE.Material).opacity = 0.42;
    this.gridHelper.rotation.x = Math.PI / 2; // Z-up 下置于 XY 平面
    this.scene.add(this.gridHelper);

    // 三轴（X 红 / Y 绿 / Z 蓝）
    const arrow = (dir: THREE.Vector3, color: number) => new THREE.ArrowHelper(dir, new THREE.Vector3(), 100, color, 18, 10);
    this.axesGroup.add(arrow(new THREE.Vector3(1, 0, 0), 0xe74c3c));
    this.axesGroup.add(arrow(new THREE.Vector3(0, 1, 0), 0x2ecc71));
    this.axesGroup.add(arrow(new THREE.Vector3(0, 0, 1), 0x3498db));
    this.scene.add(this.axesGroup);

    this.scene.add(this.blockLocal.group);
    this.scene.add(this.blockEmas.group);
    this.blockEmas.group.visible = false;

    const boxGeo = new THREE.EdgesGeometry(new THREE.BoxGeometry(1, 1, 1));
    this.selectionBox = new THREE.Mesh(boxGeo, new THREE.MeshBasicMaterial({ color: '#38bdf8', wireframe: true, depthTest: false }));
    this.selectionBox.visible = false;
    this.scene.add(this.selectionBox);

    this.bindPointerEvents();
    this.resize();
    const ro = new ResizeObserver(() => this.resize());
    ro.observe(container);
    (this as any)._ro = ro;

    this.unsubscribe = useStore.subscribe((state, prev) => {
      this.scheduleSync();
      if (state.viewCommand !== prev.viewCommand && state.viewCommand) {
        this.executeCommand(state.viewCommand.cmd);
      }
      if (state.projection !== prev.projection) {
        this.switchProjection(state.projection);
      }
      if (state.benchmarkScale !== prev.benchmarkScale && state.benchmarkScale > 0) {
        this.needsRender = true;
      }
    });

    this.syncFromState(useStore.getState());
    this.lastTickAt = performance.now();
    this.animate();
    // RAF 兜底：部分浏览器在未聚焦/未前台窗口下 visibilityState=visible 但仍冻结 RAF，
    // 用 40ms 定时器保证三维视图、动画、自动旋转与 FPS 统计照常更新。
    this.frameTimer = window.setInterval(() => {
      if (this.disposed) return;
      const now = performance.now();
      if (now - this.lastTickAt > 110) this.tick(now);
    }, 40);
    (window as any).__geolabEngine = this;
    (window as any).__geolabStore = useStore;
  }

  // ------------------------------------------------------------- 尺寸与相机
  private activeBounds(): number[] {
    const s = useStore.getState();
    const c = s.contexts.find((x) => x.id === s.context);
    if (c) return c.world_bounds;
    return [682200, 682900, 9242450, 9243600, 450, 1080];
  }

  private contextOrigin(): number[] {
    const s = useStore.getState();
    const c = s.contexts.find((x) => x.id === s.context);
    return c ? c.render_origin : [0, 0, 0];
  }

  private localBoundsBox(): THREE.Box3 {
    const wb = this.activeBounds();
    const o = this.contextOrigin();
    return new THREE.Box3(
      new THREE.Vector3(wb[0] - o[0], wb[2] - o[1], wb[4] - o[2]),
      new THREE.Vector3(wb[1] - o[0], wb[3] - o[1], wb[5] - o[2]),
    );
  }

  private fitContextInitial() {
    const b = this.localBoundsBox();
    const center = b.getCenter(new THREE.Vector3());
    const size = b.getSize(new THREE.Vector3()).length();
    const ctx = useStore.getState().context;
    // 矿脉走向北偏西 340°：从东南方向斜视最有地质感
    if (ctx === 'emas01') {
      this.flyTo(center.clone().add(new THREE.Vector3(size * 0.56, -size * 0.9, size * 0.6)), center, 0);
    } else {
      this.flyTo(center.clone().add(new THREE.Vector3(size * 0.82, -size * 1.05, size * 0.78)), center, 0);
    }
  }

  private switchProjection(mode: 'perspective' | 'orthographic') {
    const pos = this.camera.position.clone();
    const target = this.controls.target.clone();
    const q = this.camera.quaternion.clone();
    const aspect = this.container.clientWidth / Math.max(1, this.container.clientHeight);
    const targetDist = pos.distanceTo(target);
    if (mode === 'orthographic') {
      const halfH = Math.max(50, targetDist * Math.tan(THREE.MathUtils.degToRad(21)));
      const oc = new THREE.OrthographicCamera(-halfH * aspect, halfH * aspect, halfH, -halfH, -100000, 1000000);
      oc.up.set(0, 0, 1);
      oc.position.copy(pos);
      oc.quaternion.copy(q);
      oc.updateProjectionMatrix();
      this.camera = oc;
    } else {
      const pc = new THREE.PerspectiveCamera(42, aspect, 0.5, 2000000);
      pc.up.set(0, 0, 1);
      pc.position.copy(pos);
      pc.quaternion.copy(q);
      pc.updateProjectionMatrix();
      this.camera = pc;
    }
    this.controls.dispose();
    this.controls = new OrbitControls(this.camera, this.renderer.domElement);
    this.controls.enableDamping = true;
    this.controls.screenSpacePanning = true;
    this.controls.target.copy(target);
    this.controls.update();
    this.controls.addEventListener('change', () => { this.needsRender = true; });
    this.needsRender = true;
  }

  resize() {
    const w = Math.max(1, this.container.clientWidth);
    const h = Math.max(1, this.container.clientHeight);
    this.renderer.setSize(w, h, false);
    if ((this.camera as THREE.PerspectiveCamera).isPerspectiveCamera) {
      (this.camera as THREE.PerspectiveCamera).aspect = w / h;
      this.camera.updateProjectionMatrix();
    } else if ((this.camera as THREE.OrthographicCamera).isOrthographicCamera) {
      const oc = this.camera as THREE.OrthographicCamera;
      const halfH = (oc.top - oc.bottom) / 2 || 500;
      oc.left = -halfH * (w / h); oc.right = halfH * (w / h);
      oc.updateProjectionMatrix();
    }
    this.needsRender = true;
  }

  flyTo(pos: THREE.Vector3, target: THREE.Vector3, dur = 480) {
    if (dur <= 0) {
      this.camera.position.copy(pos);
      this.controls.target.copy(target);
      this.controls.update();
      this.needsRender = true;
      return;
    }
    this.tween = { t0: performance.now(), fromPos: this.camera.position.clone(), toPos: pos.clone(), fromTarget: this.controls.target.clone(), toTarget: target.clone(), dur };
  }

  flyToBox(box: THREE.Box3, dur = 480) {
    const center = box.getCenter(new THREE.Vector3());
    const size = box.getSize(new THREE.Vector3()).length();
    const dist = Math.max(30, size * 1.55);
    const dir = new THREE.Vector3(0.55, -0.72, 0.52).normalize();
    this.flyTo(center.clone().add(dir.multiplyScalar(dist)), center, dur);
  }

  executeCommand(cmd: string) {
    const b = this.localBoundsBox();
    const c = b.getCenter(new THREE.Vector3());
    const size = b.getSize(new THREE.Vector3()).length() || 1000;
    if (cmd === 'reset' || cmd === 'fit_all') {
      if (cmd === 'fit_all') {
        // 合并可见对象包围盒
        const merged = new THREE.Box3();
        this.meshes.forEach((m) => { if (m.group.visible) merged.union(new THREE.Box3().setFromObject(m.group)); });
        this.dhLayers.forEach((d) => { if (d.group.visible) merged.union(new THREE.Box3().setFromObject(d.group)); });
        if (this.blockLocal.group.visible && this.blockLocal.visibleCount > 0) merged.union(new THREE.Box3().setFromObject(this.blockLocal.getMesh()));
        if (this.blockEmas.group.visible && this.blockEmas.visibleCount > 0) merged.union(new THREE.Box3().setFromObject(this.blockEmas.getMesh()));
        if (!merged.isEmpty()) { this.flyToBox(merged); return; }
      }
      this.fitContextInitial();
    } else if (cmd === 'top') {
      this.flyTo(c.clone().add(new THREE.Vector3(0.001, -0.01, size)), c);
    } else if (cmd === 'front') {
      this.flyTo(c.clone().add(new THREE.Vector3(0, -size, size * 0.06)), c);
    } else if (cmd === 'side') {
      this.flyTo(c.clone().add(new THREE.Vector3(size, 0, size * 0.06)), c);
    } else if (cmd === 'iso') {
      this.fitContextInitial();
    } else if (cmd === 'focus_selection') {
      const s = useStore.getState();
      if (s.selectedBlock?.render_center) {
        const [x, y, z] = s.selectedBlock.render_center;
        const t = new THREE.Vector3(x, y, z);
        const d = Math.max(140, (s.selectedBlock.size?.[0] || 50) * 8);
        this.flyTo(t.clone().add(new THREE.Vector3(d, -d, d * 0.7)), t);
      } else if (s.selectedHole) {
        this.focusHoleById(s.selectedHole.hole_id);
      }
    }
  }

  // ------------------------------------------------------------- 同步状态
  private scheduleSync() {
    if (this.disposed) return;
    queueMicrotask(() => {
      if (!this.disposed) this.syncFromState(useStore.getState());
    });
  }

  private syncFromState(s = useStore.getState()) {
    const ctxChanged = this.lastContext !== s.context;
    this.lastContext = s.context;

    // 更新背景色与网格/坐标轴尺寸
    const theme = s.theme;
    this.scene.background = new THREE.Color(theme === 'dark' ? '#141922' : '#dfe6ef');
    const lb = this.localBoundsBox();
    const originO = this.contextOrigin();
    const ctx = s.contexts.find((c) => c.id === s.context);
    if (ctx) {
      const wb = ctx.world_bounds;
      this.gridHelper.scale.setScalar(Math.max(1, (wb[1] - wb[0]) / 1200));
      const cxLocal = (wb[0] + wb[1]) / 2 - originO[0];
      const cyLocal = (wb[2] + wb[3]) / 2 - originO[1];
      this.gridHelper.position.set(cxLocal, cyLocal, wb[4] - originO[2] - 2);
      this.axesGroup.position.set(wb[0] - originO[0], wb[2] - originO[1], wb[4] - originO[2]);
      const span = Math.max(wb[1] - wb[0], wb[3] - wb[2]);
      this.axesGroup.scale.setScalar(Math.max(0.5, span / 600));
    }

    const originKey = `${s.context}:${originO.join(',')}:${s.contexts.length}`;
    const originChanged = this.lastOriginKey !== originKey && ctx !== undefined;
    if (originChanged) this.lastOriginKey = originKey;
    if (ctxChanged || originChanged) {
      this.selectionBox.visible = false;
      if (ctx !== undefined) this.fitContextInitial();
    }

    this.syncObjects(s, ctxChanged);
    this.syncBlocks(s, ctxChanged);
    this.syncClipping(s);
    this.needsRender = true;
  }

  private syncObjects(s = useStore.getState(), force = false) {
    const tree = s.tree;
    if (!tree) return;
    const objectsSig = JSON.stringify([s.context, s.dhColorBy, s.dhVersion, s.selectedHole?.hole_id, s.objects, Object.keys(s.objects).length]);
    const keysChanged = objectsSig !== this.lastObjectsSig;
    this.lastObjectsSig = objectsSig;
    if (!force && !keysChanged) {
      // 高亮孔更新仍需要响应
    }

    // 1. 网格 / 矿体层
    for (const o of tree.objects) {
      const isMeshKind = o.kind === 'mesh' || o.kind === 'orebody';
      const active = isMeshKind && !o.disabled && o.context === s.context && !!s.objects[o.id]?.visible;
      if (!isMeshKind) continue;
      let layer = this.meshes.get(o.id);
      if (!layer) {
        layer = new MeshLayer(o.id);
        this.meshes.set(o.id, layer);
        this.scene.add(layer.group);
      }
      layer.group.visible = active;
      if (!active) continue;
      const ov = s.objects[o.id] || { color: o.color, opacity: o.opacity ?? 1 };
      layer.setVisual(ov.color, ov.opacity);
      // 异步加载（只首次加载实际几何；换色由 setVisual 完成）
      if (!(layer as any)._loadingObj) {
        (layer as any)._loadingObj = true;
        layer.load(o.id, ov.color, ov.opacity).then(() => {
          (layer as any)._loadingObj = false;
          layer!.setVisual(ov.color, ov.opacity);
          this.needsRender = true;
        });
      }
    }

    // 2. 钻孔层
    for (const o of tree.objects.filter((x) => x.kind === 'drillholes')) {
      const active = o.context === s.context && !!s.objects[o.id]?.visible;
      let layer = this.dhLayers.get(o.id);
      if (!layer) {
        layer = new DrillholeLayer(o.id);
        this.dhLayers.set(o.id, layer);
        this.scene.add(layer.group);
      }
      layer.group.visible = active;
      if (!active) continue;
      const dataKey = `${o.context}|${s.dhColorBy}|${s.dhVersion}`;
      const prevKey = this.dhKeys.get(o.id);
      if (prevKey !== dataKey || !(layer as any)._hasData) {
        this.dhKeys.set(o.id, dataKey);
        (layer as any)._loadingData = dataKey;
        apiGet<DrillholeTrajectoriesResponse>(`/api/v1/drillholes/trajectories?context=${encodeURIComponent(o.context)}&color_by=${encodeURIComponent(s.dhColorBy)}&version=${encodeURIComponent(s.dhVersion)}`)
          .then((res) => {
            if (this.dhKeys.get(o.id) !== dataKey) return;
            this.dhDataCache.set(o.context, res);
            (layer as any)._hasData = true;
            const sNow = useStore.getState();
            const hid = sNow.selectedHole?.hole_id || sNow.holeFocusTarget?.holeId;
            layer!.setData(res, hid, sNow.holeFocusTarget?.holeId);
            this.needsRender = true;
          })
          .catch((e) => console.error('钻孔轨迹加载失败:', e));
      } else {
        // 仅高亮变化时重绘管线
        const targetH = s.holeFocusTarget?.holeId || s.selectedHole?.hole_id || null;
        if ((layer as any)._lastHighlight !== targetH) {
          (layer as any)._lastHighlight = targetH;
          layer.setHighlightHole(targetH);
        }
      }
    }

    // POR 侵入体编录高亮（dh-epsg4547 上下文）
    const showPor = !!s.objects['intr-por']?.visible && s.context === 'dh-epsg4547';
    if (showPor) this.buildPorOverlay();
    else if (this.porOverlay) {
      this.scene.remove(this.porOverlay);
      this.porOverlay.geometry.dispose();
      (this.porOverlay.material as THREE.Material).dispose();
      this.porOverlay = null;
    }

    // 钻孔聚焦指令（AI 或搜索触发）
    if (s.holeFocusTarget && (this as any)._lastHoleFocusNonce !== s.holeFocusTarget.nonce) {
      (this as any)._lastHoleFocusNonce = s.holeFocusTarget.nonce;
      const hid = s.holeFocusTarget.holeId;
      window.setTimeout(() => {
        this.focusHoleById(hid);
        if ((this as any)._lastHoleHighlighted !== hid) {
          window.setTimeout(() => this.focusHoleById(hid), 700);
        }
      }, 200);
    }
  }

  private buildPorOverlay() {
    const cached = this.dhDataCache.get('dh-epsg4547');
    if (!cached || (this.porOverlay as any)?._built) return;
    const pos: number[] = [];
    for (const h of cached.holes) {
      const flat = h.points_rel;
      for (let s = 0; s < h.seg_lith.length && s < (flat.length / 3 - 1); s++) {
        if (h.seg_lith[s] === 'POR' || h.seg_lith[s] === 'SKN') {
          const a = s * 3, b = (s + 1) * 3;
          pos.push(flat[a], flat[a + 1], flat[a + 2], flat[b], flat[b + 1], flat[b + 2]);
        }
      }
    }
    const g = new THREE.BufferGeometry();
    g.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3));
    this.porOverlay = new THREE.LineSegments(g, new THREE.LineBasicMaterial({ color: '#ff4fd8', depthTest: false, transparent: true, opacity: 0.95 }));
    (this.porOverlay as any)._built = true;
    this.porOverlay.renderOrder = 990;
    this.scene.add(this.porOverlay);
    this.needsRender = true;
  }

  private async ensureBlockData(dataset: string, runId: string, benchmark: number): Promise<{ view: BlockArraysView; runId: string; origin: number[] } | null> {
    const cacheKey = benchmark > 0 ? `bench|${benchmark}` : `${dataset}|${runId}`;
    if (this.blockCache.has(cacheKey)) {
      const c = this.blockCache.get(cacheKey)!;
      return { view: c.view, runId, origin: [0, 0, 0] };
    }
    const qRun = runId ? `&run_id=${encodeURIComponent(runId)}` : '';
    const manifest = await apiGet<any>(`/api/v1/blocks/manifest?dataset=${dataset}${qRun}`);
    const benchQ = benchmark > 0 ? `&benchmark=${benchmark}` : '';
    const buf = await fetchBinary(`/api/v1/blocks/binary?dataset=${dataset}${qRun}${benchQ}`);
    let ids: string[];
    if (benchmark > 0) {
      ids = Array.from({ length: Math.floor(buf.byteLength / 96) }, (_, i) => `BENCH-${i}`);
    } else {
      const idsResp = await apiGet<{ ids: string[] }>(`/api/v1/blocks/ids?dataset=${dataset}${qRun}`);
      ids = idsResp.ids || [];
    }
    const view = parseBlockBinary(buf, ids, manifest.render_origin || [0, 0, 0]);
    this.blockCache.set(cacheKey, { view, ids });
    return { view, runId: manifest.run_id, origin: manifest.render_origin || [0, 0, 0] };
  }

  private syncBlocks(s = useStore.getState(), force = false) {
    const wantLocal = s.context === 'local-mo' && (!!s.objects['bm-local']?.visible || s.benchmarkScale > 0 || s.versionCompare.enabled);
    const wantEmas = s.context === 'emas01' && !!s.objects['bm-emas']?.visible && s.benchmarkScale === 0;

    if (s.benchmarkScale > 0 && wantLocal) {
      this.blockLocal.group.visible = true;
      this.blockEmas.group.visible = false;
      if (this.blockKeys.local !== `bench|${s.benchmarkScale}`) {
        const key = `bench|${s.benchmarkScale}`;
        this.blockKeys.local = key;
        this.ensureBlockData('local', '', s.benchmarkScale).then((r) => {
          if (this.blockKeys.local !== key || !r) return;
          this.blockLocal.setData(r.view, 'benchmark');
          this.applyBlockFilter(useStore.getState(), true);
          this.flyTo(new THREE.Vector3(1600, -1800, 1900), new THREE.Vector3(600, 600, 0), 250);
        });
      } else {
        this.applyBlockFilter(s);
      }
      return;
    }

    // 版本差异对比
    if (s.versionCompare.enabled && wantLocal) {
      this.blockLocal.group.visible = false;
      this.blockEmas.group.visible = false;
      void this.syncVersionDiff(s);
      return;
    } else if (this.diffMesh) {
      this.scene.remove(this.diffMesh);
      this.diffMesh.dispose();
      this.diffMesh = null;
    }

    this.blockLocal.group.visible = wantLocal;
    this.blockEmas.group.visible = wantEmas;

    if (wantLocal) {
      const key = `local|${s.blockRunId}`;
      if (this.blockKeys.local !== key || !(this.blockLocal.view)) {
        this.blockKeys.local = key;
        this.ensureBlockData('local', s.blockRunId, 0).then((r) => {
          if (this.blockKeys.local !== key || !r) return;
          this.blockLocal.setData(r.view, 'local');
          this.applyBlockFilter(useStore.getState(), true);
          this.needsRender = true;
        });
      } else {
        this.applyBlockFilter(s);
      }
    }
    if (wantEmas) {
      const key = `emas|orebit`;
      if (this.blockKeys.emas !== key || !(this.blockEmas.view)) {
        this.blockKeys.emas = key;
        this.ensureBlockData('orebit_vein', '', 0).then((r) => {
          if (this.blockKeys.emas !== key || !r) return;
          this.blockEmas.setData(r.view, 'orebit_vein');
          this.applyBlockFilter(useStore.getState(), true);
          this.needsRender = true;
        });
      } else {
        this.applyBlockFilter(s);
      }
    }
    // 外部 focusBlock 请求定位
    if (s.blockFocusTarget) {
      const target = s.blockFocusTarget;
      if ((this as any)._lastFocusBlockNonce !== target.nonce) {
        (this as any)._lastFocusBlockNonce = target.nonce;
        window.setTimeout(() => this.focusBlockById(target.blockId), 120);
      }
    }
  }

  private lastAppliedViewLocal: BlockArraysView | null = null;
  private lastAppliedViewEmas: BlockArraysView | null = null;

  private applyBlockFilter(s = useStore.getState(), force = false) {
    const opL = s.objects['bm-local']?.opacity ?? 1;
    const opE = s.objects['bm-emas']?.opacity ?? 1;
    const filterKey = JSON.stringify([
      s.blockColorField, s.blockMinGrade, s.blockMaxGrade, opL, opE,
      s.blockFilterElement, s.blockDomains, s.blockLevel, s.blockOnlyIds?.length, s.blockOnlyIds?.slice(0, 10),
      s.blockColorRange, s.selectedBlock?.block_id,
    ]);
    if (!force && filterKey === this.lastFilterKey
      && this.blockLocal.view === this.lastAppliedViewLocal
      && this.blockEmas.view === this.lastAppliedViewEmas) return;
    this.lastFilterKey = filterKey;
    this.lastAppliedViewLocal = this.blockLocal.view;
    this.lastAppliedViewEmas = this.blockEmas.view;
    const f: BlockFilter = {
      colorField: s.blockColorField,
      minGrade: s.blockMinGrade,
      maxGrade: s.blockMaxGrade,
      filterElement: s.blockFilterElement || undefined,
      domains: s.blockDomains.length ? s.blockDomains : null,
      level: s.blockLevel,
      onlyIds: s.blockOnlyIds ? new Set(s.blockOnlyIds) : null,
    };
    this.blockLocal.update(f, s.blockColorRange, opL, s.selectedBlock?.block_id);
    this.blockEmas.update(f, s.blockColorRange, opE, s.selectedBlock?.block_id);
    this.needsRender = true;
  }

  private async syncVersionDiff(s = useStore.getState()) {
    const key = `${s.versionCompare.runA}|${s.versionCompare.runB}`;
    if ((this as any)._diffKey === key && this.diffMesh) return;
    (this as any)._diffKey = key;
    const [a, b] = await Promise.all([
      this.ensureBlockData('local', s.versionCompare.runA, 0),
      this.ensureBlockData('local', s.versionCompare.runB, 0),
    ]);
    if (!a || !b || !s.versionCompare.enabled) return;
    const mapA = new Map<string, number>();
    for (let i = 0; i < a.view.ids.length; i++) mapA.set(a.view.ids[i], i);
    const diffs: DiffItem[] = [];
    let nAdded = 0, nRemoved = 0, nChanged = 0;
    const mapB = new Map<string, number>();
    for (let j = 0; j < b.view.ids.length; j++) {
      const id = b.view.ids[j];
      mapB.set(id, j);
      const ib = j * 24;
      const ia = mapA.get(id);
      if (ia === undefined) {
        nAdded++;
        diffs.push({ x: b.view.data[ib], y: b.view.data[ib + 1], z: b.view.data[ib + 2], sx: b.view.data[ib + 3], sy: b.view.data[ib + 4], sz: b.view.data[ib + 5], color: '#22c55e', id });
      } else {
        const ga = a.view.data[ia * 24 + 12], gb = b.view.data[ib + 12];
        if (Number.isFinite(ga) && Number.isFinite(gb) && Math.abs(gb - ga) > 1e-4) {
          nChanged++;
          const col = gb > ga ? '#f97316' : '#38bdf8';
          diffs.push({ x: b.view.data[ib], y: b.view.data[ib + 1], z: b.view.data[ib + 2], sx: b.view.data[ib + 3], sy: b.view.data[ib + 4], sz: b.view.data[ib + 5], color: col, id });
        }
      }
    }
    for (const [id, ia] of mapA.entries()) {
      if (!mapB.has(id)) {
        nRemoved++;
        const i = ia * 24;
        diffs.push({ x: a.view.data[i], y: a.view.data[i + 1], z: a.view.data[i + 2], sx: a.view.data[i + 3] * 1.05, sy: a.view.data[i + 4] * 1.05, sz: a.view.data[i + 5] * 1.05, color: '#ef4444', id });
      }
    }
    (this as any)._diffStats = { nAdded, nRemoved, nChanged, total: diffs.length };
    if (this.diffMesh) { this.scene.remove(this.diffMesh); this.diffMesh.dispose(); }
    const geo = new THREE.BoxGeometry(1, 1, 1);
    const mat = new THREE.MeshStandardMaterial({ roughness: 0.65, transparent: true, opacity: 0.92 });
    const im = new THREE.InstancedMesh(geo, mat, Math.max(diffs.length, 1));
    const m = new THREE.Matrix4();
    const col = new THREE.Color();
    diffs.forEach((d, k) => {
      m.makeScale(d.sx, d.sy, d.sz);
      m.setPosition(d.x, d.y, d.z);
      im.setMatrixAt(k, m);
      im.setColorAt(k, col.set(d.color));
    });
    im.count = diffs.length;
    im.userData.diffIds = diffs.map((d) => d.id);
    this.diffMesh = im;
    this.scene.add(im);
    this.needsRender = true;
  }

  getDiffStats() { return (this as any)._diffStats || null; }

  private syncClipping(s = useStore.getState()) {
    if (!s.clipEnabled) {
      this.renderer.clippingPlanes = [];
      return;
    }
    const n = new THREE.Vector3(s.clipAxis === 'X' ? 1 : 0, s.clipAxis === 'Y' ? 1 : 0, s.clipAxis === 'Z' ? 1 : 0);
    if (s.clipInvert) n.negate();
    // plane: n · p + constant = 0 → 保留 n · p + constant >= 0 半空间
    const pos = s.clipPos;
    this.clipPlane.normal.copy(n);
    this.clipPlane.constant = s.clipInvert ? pos : -pos;
    this.useClip2 = s.sliceSpanEnabled;
    if (this.useClip2) {
      const n2 = n.clone().negate();
      this.clipPlane2.normal.copy(n2);
      this.clipPlane2.constant = pos + s.sliceSpan;
    }
    this.renderer.clippingPlanes = this.useClip2 ? [this.clipPlane, this.clipPlane2] : [this.clipPlane];
    this.needsRender = true;
  }

  // ------------------------------------------------------------- 钻孔与块体定位
  focusHoleById(holeId: string) {
    (this as any)._lastHoleHighlighted = holeId;
    const layer = this.dhLayers.get(holeId.startsWith('CKR') ? 'dh-emas' : 'dh-local');
    const data = this.dhDataCache.get(holeId.startsWith('CKR') ? 'emas01' : 'dh-epsg4547');
    const h = data?.holes.find((x) => x.hole_id === holeId);
    if (!h) return;
    const pts = h.points_rel;
    const midIdx = Math.floor(pts.length / 6) * 3;
    const target = new THREE.Vector3(pts[midIdx], pts[midIdx + 1], pts[midIdx + 2]);
    layer?.setHighlightHole(holeId);
    const dist = Math.max(70, h.total_depth * 1.35);
    this.flyTo(target.clone().add(new THREE.Vector3(dist * 0.52, -dist * 0.68, dist * 0.32)), target);
  }

  focusBlockById(blockId: string) {
    for (const layer of [this.blockLocal, this.blockEmas]) {
      if (!layer.view) continue;
      const i = layer.view.ids.indexOf(blockId);
      if (i >= 0) {
        const b = i * 24;
        const t = new THREE.Vector3(layer.view.data[b], layer.view.data[b + 1], layer.view.data[b + 2]);
        const d = Math.max(180, layer.view.data[b + 3] * 10);
        this.flyTo(t.clone().add(new THREE.Vector3(d * 0.7, -d * 0.85, d * 0.6)), t);
        return;
      }
    }
  }

  // ------------------------------------------------------------- 鼠标交互
  private bindPointerEvents() {
    const el = this.renderer.domElement;
    el.addEventListener('contextmenu', (e) => e.preventDefault());
    el.addEventListener('pointerdown', (e) => {
      this.pointerDown = { x: e.clientX, y: e.clientY, button: e.button, t: performance.now() };
      if (useStore.getState().boxSelectMode && e.button === 0) {
        this.boxStart = { x: e.clientX, y: e.clientY };
        this.controls.enabled = false;
      }
      this.tween = null;
    });
    window.addEventListener('pointermove', this.onWindowPointerMove);
    window.addEventListener('pointerup', this.onWindowPointerUp);
    el.addEventListener('pointermove', (e) => {
      const rect = el.getBoundingClientRect();
      if (this.boxStart) {
        const x = e.clientX - rect.left, y = e.clientY - rect.top;
        this.drawRubberBand(Math.min(this.boxStart.x - rect.left, x), Math.min(this.boxStart.y - rect.top, y), Math.abs(x - (this.boxStart.x - rect.left)), Math.abs(y - (this.boxStart.y - rect.top)));
        return;
      }
      this.hoverPending = { x: e.clientX - rect.left, y: e.clientY - rect.top };
    });
    el.addEventListener('pointerleave', () => {
      this.hoverPending = null;
      this.callbacks.onHover(null);
    });
    el.addEventListener('dblclick', () => {
      if (useStore.getState().selectedBlock) {
        this.focusBlockById(useStore.getState().selectedBlock!.block_id);
      } else if (useStore.getState().selectedHole) {
        this.focusHoleById(useStore.getState().selectedHole!.hole_id);
      }
    });
  }

  private rubberEl: HTMLDivElement | null = null;
  private drawRubberBand(x: number, y: number, w: number, h: number) {
    if (!this.rubberEl) {
      const d = document.createElement('div');
      d.style.cssText = 'position:absolute;border:1px solid #38bdf8;background:rgba(56,189,248,0.16);pointer-events:none;z-index:15;';
      this.container.appendChild(d);
      this.rubberEl = d;
    }
    Object.assign(this.rubberEl.style, { display: 'block', left: `${x}px`, top: `${y}px`, width: `${w}px`, height: `${h}px` });
  }

  private onWindowPointerMove = () => {
    // handled on element for hover; global move only for box select drag release guard
  };

  private onWindowPointerUp = (e: PointerEvent) => {
    if (this.boxStart) {
      const rect = this.renderer.domElement.getBoundingClientRect();
      const sx = this.boxStart.x - rect.left, sy = this.boxStart.y - rect.top;
      const ex = e.clientX - rect.left, ey = e.clientY - rect.top;
      this.boxStart = null;
      this.controls.enabled = true;
      if (this.rubberEl) this.rubberEl.style.display = 'none';
      if (Math.hypot(ex - sx, ey - sy) > 6) {
        const minX = (Math.min(sx, ex) / rect.width) * 2 - 1;
        const maxX = (Math.max(sx, ex) / rect.width) * 2 - 1;
        const minY = -((Math.max(sy, ey) / rect.height) * 2 - 1);
        const maxY = -((Math.min(sy, ey) / rect.height) * 2 - 1);
        const activeLayer = this.blockEmas.group.visible ? this.blockEmas : this.blockLocal;
        const ids = activeLayer.selectInRect(minX, minY, maxX, maxY, this.camera);
        useStore.setState({ selectedBlockIds: ids, bottomOpen: true, bottomTab: 'table' });
        useStore.getState().notify(`框选命中 ${ids.length} 个块体`, 'info');
        useStore.getState().setViewState({ boxSelectMode: false });
      }
      return;
    }
    const dist = Math.hypot(e.clientX - this.pointerDown.x, e.clientY - this.pointerDown.y);
    if (dist > 5 || this.pointerDown.button !== 0 || !this.container.contains(e.target as Node)) return;
    this.handleClick(e);
  };

  private pickAt(clientX: number, clientY: number): { kind: 'block' | 'hole' | 'object' | 'diff'; id: string; dataset?: string; point?: THREE.Vector3 } | null {
    const rect = this.renderer.domElement.getBoundingClientRect();
    const ndc = new THREE.Vector2(((clientX - rect.left) / rect.width) * 2 - 1, -((clientY - rect.top) / rect.height) * 2 + 1);
    const ray = new THREE.Raycaster();
    ray.params.Line.threshold = 2.5;

    // 优先块体实例（精确 instanceId）
    for (const layer of [this.blockEmas, this.blockLocal]) {
      if (!layer.group.visible || layer.visibleCount === 0) continue;
      const hits = ray.intersectObject(layer.getMesh(), false);
      if (hits.length && hits[0].instanceId !== undefined) {
        const bid = layer.blockIdFromInstanceId(hits[0].instanceId);
        if (bid) return { kind: 'block', id: bid, dataset: layer.dataset, point: hits[0].point };
      }
    }
    if (this.diffMesh && this.diffMesh.visible) {
      const hits = ray.intersectObject(this.diffMesh, false);
      if (hits.length && hits[0].instanceId !== undefined) {
        const ids = (this.diffMesh.userData.diffIds || []) as string[];
        return { kind: 'diff', id: ids[hits[0].instanceId] || '', dataset: 'local', point: hits[0].point };
      }
    }
    // 钻孔轨迹（线段）
    const lineTargets: { obj: THREE.Object3D; layer: DrillholeLayer }[] = [];
    for (const layer of this.dhLayers.values()) {
      if (layer.group.visible && layer.pickableLine) lineTargets.push({ obj: layer.pickableLine, layer });
    }
    for (const t of lineTargets) {
      const hits = ray.intersectObject(t.obj, false);
      if (hits.length && hits[0].index !== undefined) {
        const hid = t.layer.holeIdFromVertexIndex(hits[0].index);
        if (hid) return { kind: 'hole', id: hid, point: hits[0].point };
      }
    }
    // 面模型对象
    const meshObjs: THREE.Object3D[] = [];
    for (const [id, layer] of this.meshes.entries()) {
      if (layer.group.visible) meshObjs.push(layer.group);
    }
    const mhits = ray.intersectObjects(meshObjs, true);
    if (mhits.length) {
      let obj: THREE.Object3D | null = mhits[0].object;
      while (obj && !obj.userData.objectId) obj = obj.parent;
      if (obj?.userData.objectId) return { kind: 'object', id: obj.userData.objectId, point: mhits[0].point };
    }
    return null;
  }

  private handleClick(e: MouseEvent) {
    const p = this.pickAt(e.clientX, e.clientY);
    if (!p) return;
    const s = useStore.getState();
    if (p.kind === 'block') {
      s.selectBlock(p.id, p.dataset);
      if (e.ctrlKey || e.shiftKey) {
        const cur = new Set(s.selectedBlockIds);
        if (cur.has(p.id)) cur.delete(p.id); else cur.add(p.id);
        s.setViewState({ selectedBlockIds: Array.from(cur), bottomOpen: true, bottomTab: 'table' });
      }
    } else if (p.kind === 'hole') {
      s.selectHole(p.id, false);
    } else if (p.kind === 'object') {
      s.selectObject(p.id);
    } else if (p.kind === 'diff') {
      s.focusBlock(p.id, 'local');
    }
  }

  private processHover(now: number) {
    if (!this.hoverPending || this.boxStart || now - this.lastHoverTime < 90) return;
    this.lastHoverTime = now;
    const { x, y } = this.hoverPending;
    const rect = this.renderer.domElement.getBoundingClientRect();
    const p = this.pickAt(rect.left + x, rect.top + y);
    if (!p) { this.callbacks.onHover(null); return; }
    if (p.kind === 'block') {
      const layer = p.dataset === 'orebit_vein' ? this.blockEmas : this.blockLocal;
      const idx = layer.view ? layer.view.ids.indexOf(p.id) : -1;
      let extra = '';
      if (idx >= 0 && layer.view) {
        const b = idx * 24;
        const f = useStore.getState().blockColorField;
        const offMap: Record<string, number> = { Mo: 12, Cu: 13, Re: 14, Au: 15, Ag: 16, density: 22, tonnage: 23 };
        const v = layer.view.data[b + (offMap[f] ?? 12)];
        extra = `\n${f}=${Number.isFinite(v) ? v.toFixed(3) : '—'} · 域 ${layer.view.data[b + 8]} · L${layer.view.data[b + 7]}`;
      }
      this.callbacks.onHover({ x, y, text: `${p.id}${extra}\n点击查询属性 · 双击定位` });
    } else if (p.kind === 'hole') {
      const data = this.dhDataCache.get(p.id.startsWith('CKR') ? 'emas01' : 'dh-epsg4547');
      const h = data?.holes.find((x) => x.hole_id === p.id);
      this.callbacks.onHover({ x, y, text: `${p.id}\n孔深 ${h ? h.total_depth.toFixed(1) + ' m' : '—'} · 孔口 Z=${h ? h.collar[2].toFixed(1) : ''}\n点击查看轨迹/岩性/化验曲线` });
    } else {
      this.callbacks.onHover({ x, y, text: p.id });
    }
  }

  // ------------------------------------------------------------- 渲染循环
  setAutoRotate(v: boolean) { this.autoRotate = v; this.needsRender = true; }

  /** 确定性多帧吞吐压测：同步连续渲染 n 帧并返回帧率、平均帧耗时、drawCalls 与三角形数。 */
  benchmarkFrames(n = 120): { frames: number; elapsedMs: number; fps: number; avgMs: number; drawCalls: number; triangles: number } {
    const gl = this.renderer.getContext();
    const off = this.camera.position.clone().sub(this.controls.target);
    const baseX = off.x, baseY = off.y;
    // 预热 10 帧（readPixels 强制同步 GPU 管线，避免 D3D11 异步提交虚高帧率）
    const px = new Uint8Array(4);
    for (let i = 0; i < 10; i++) {
      const a = 0.01 * (i + 1);
      off.x = baseX * Math.cos(a) - baseY * Math.sin(a);
      off.y = baseX * Math.sin(a) + baseY * Math.cos(a);
      this.camera.position.copy(this.controls.target).add(off);
      this.camera.lookAt(this.controls.target);
      this.renderer.render(this.scene, this.camera);
      gl.readPixels(0, 0, 1, 1, gl.RGBA, gl.UNSIGNED_BYTE, px);
    }
    const t0 = performance.now();
    for (let i = 0; i < n; i++) {
      const a = 0.01 * (i + 10);
      off.x = baseX * Math.cos(a) - baseY * Math.sin(a);
      off.y = baseX * Math.sin(a) + baseY * Math.cos(a);
      this.camera.position.copy(this.controls.target).add(off);
      this.camera.lookAt(this.controls.target);
      this.renderer.render(this.scene, this.camera);
      gl.readPixels(0, 0, 1, 1, gl.RGBA, gl.UNSIGNED_BYTE, px);
    }
    const elapsedMs = performance.now() - t0;
    this.needsRender = true;
    return {
      frames: n,
      elapsedMs: Number(elapsedMs.toFixed(1)),
      fps: Number(((n * 1000) / Math.max(elapsedMs, 0.01)).toFixed(1)),
      avgMs: Number((elapsedMs / n).toFixed(3)),
      drawCalls: this.renderer.info.render.calls,
      triangles: this.renderer.info.render.triangles,
    };
  }

  private frameTimer = 0;
  private lastTickAt = performance.now();

  private animate = () => {
    if (this.disposed) return;
    this.raf = requestAnimationFrame(this.animate);
    this.tick(performance.now());
  };

  private tick(now: number) {
    this.lastTickAt = now;

    if (this.tween) {
      const t = Math.min(1, (now - this.tween.t0) / this.tween.dur);
      const e = 1 - Math.pow(1 - t, 3);
      this.camera.position.lerpVectors(this.tween.fromPos, this.tween.toPos, e);
      this.controls.target.lerpVectors(this.tween.fromTarget, this.tween.toTarget, e);
      if (t >= 1) this.tween = null;
      this.needsRender = true;
    }
    if (this.autoRotate) {
      // 围绕 target 缓慢旋转
      const off = this.camera.position.clone().sub(this.controls.target);
      const ang = 0.0035;
      const nx = off.x * Math.cos(ang) - off.y * Math.sin(ang);
      const ny = off.x * Math.sin(ang) + off.y * Math.cos(ang);
      off.x = nx; off.y = ny;
      this.camera.position.copy(this.controls.target).add(off);
      this.needsRender = true;
    }
    const dampingMoved = this.controls.enableDamping && (this.controls as any)._sphericalDelta?.lengthSq?.() > 1e-10;
    if (this.needsRender || dampingMoved || this.autoRotate || this.tween) {
      const r0 = performance.now();
      this.controls.update();
      this.renderer.render(this.scene, this.camera);
      const ms = performance.now() - r0;
      this.frameTimes.push(ms);
      if (this.frameTimes.length > 90) this.frameTimes.shift();
      this.fpsAccumFrames++;
      this.updateLabels();
      this.updateCameraInfo();
      this.needsRender = false;
    }
    this.processHover(now);

    if (now - this.lastPerfEmit > 1000) {
      const dt = Math.max(1, now - this.fpsWindowStart);
      const fps = Math.round((this.fpsAccumFrames * 1000) / dt);
      const avgMs = this.frameTimes.length ? this.frameTimes.reduce((a, b) => a + b, 0) / this.frameTimes.length : 0;
      const inst = (this.blockLocal.group.visible ? this.blockLocal.visibleCount : 0)
        + (this.blockEmas.group.visible ? this.blockEmas.visibleCount : 0)
        + (this.diffMesh ? this.diffMesh.count : 0);
      useStore.getState().setPerf({
        fps, drawCalls: this.renderer.info.render.calls,
        triangles: this.renderer.info.render.triangles, instances: inst, ms: Number(avgMs.toFixed(2)),
      });
      try {
        this.container.setAttribute('data-engine-debug', JSON.stringify({
          cam: this.camera.position.toArray().map((v) => Math.round(v)),
          target: this.controls.target.toArray().map((v) => Math.round(v)),
          ctx: useStore.getState().context, ctxChangedFlag: false,
          sceneChildren: this.scene.children.length,
          meshes: Array.from(this.meshes.entries()).map(([k, m]) => `${k}:${m.group.visible}:${(m as any).ready ? 'ready' : 'load'}:${m.group.children.length}`),
          dh: Array.from(this.dhLayers.entries()).map(([k, l]) => `${k}:${l.group.visible}:${(l as any)._hasData ? 'has' : 'none'}`),
          blocks: this.blockLocal.visibleCount,
          calls: this.renderer.info.render.calls, tris: this.renderer.info.render.triangles,
          ctxLost: this.renderer.getContext().isContextLost(),
        }));
      } catch { /* ignore */ }
      this.fpsAccumFrames = 0;
      this.fpsWindowStart = now;
      this.lastPerfEmit = now;
    }
  }

  private labelEls = new Map<string, HTMLDivElement>();
  private updateLabels() {
    const show = useStore.getState().showLabels && this.dhLayers.get('dh-emas')?.group.visible;
    if (!show) {
      this.labelEls.forEach((el) => { el.style.display = 'none'; });
      return;
    }
    const w = this.container.clientWidth, h = this.container.clientHeight;
    const layer = this.dhLayers.get('dh-emas');
    if (!layer) return;
    const items = layer.collarPositions();
    const seen = new Set<string>();
    const v = new THREE.Vector3();
    for (const it of items) {
      seen.add(it.hole_id);
      let el = this.labelEls.get(it.hole_id);
      if (!el) {
        el = document.createElement('div');
        el.className = 'vp-label';
        el.textContent = it.hole_id;
        this.labelContainer.appendChild(el);
        this.labelEls.set(it.hole_id, el);
      }
      v.copy(it.pos).project(this.camera);
      if (v.z < -1 || v.z > 1) { el.style.display = 'none'; continue; }
      el.style.display = 'block';
      el.style.left = `${(v.x * 0.5 + 0.5) * w}px`;
      el.style.top = `${(-v.y * 0.5 + 0.5) * h}px`;
    }
    this.labelEls.forEach((el, id) => { if (!seen.has(id)) el.style.display = 'none'; });
  }

  private lastCamInfo = 0;
  private updateCameraInfo() {
    if (!this.callbacks.onCameraInfo) return;
    const now = performance.now();
    if (now - this.lastCamInfo < 300) return;
    this.lastCamInfo = now;
    const o = this.contextOrigin();
    const posW = this.camera.position.clone().add(new THREE.Vector3(o[0], o[1], o[2]));
    const tarW = this.controls.target.clone().add(new THREE.Vector3(o[0], o[1], o[2]));
    const dist = this.camera.position.distanceTo(this.controls.target);
    const worldPerPx = (2 * dist * Math.tan(THREE.MathUtils.degToRad(21))) / Math.max(1, this.container.clientHeight);
    let scaleLen = 10;
    const targetPx = 100 * worldPerPx;
    const pow = Math.pow(10, Math.floor(Math.log10(Math.max(targetPx, 1))));
    for (const m of [1, 2, 5, 10]) if (m * pow <= targetPx * 1.2) scaleLen = m * pow;
    const scalePx = Math.round(scaleLen / worldPerPx);
    const az = ((Math.atan2(this.camera.position.x - this.controls.target.x, this.camera.position.y - this.controls.target.y) * 180) / Math.PI + 360) % 360;
    this.callbacks.onCameraInfo({
      scaleLabel: scaleLen >= 1000 ? `${scaleLen / 1000} km` : `${Math.round(scaleLen)} m`,
      scalePx: Math.max(40, Math.min(180, scalePx)),
      cameraPosWorld: posW.toArray(), targetWorld: tarW.toArray(), azimuth: az,
      colorRange: this.blockLocal.group.visible ? this.blockLocal.currentRange : (this.blockEmas.group.visible ? this.blockEmas.currentRange : undefined),
    });
  }

  dispose() {
    this.disposed = true;
    cancelAnimationFrame(this.raf);
    window.clearInterval(this.frameTimer);
    this.unsubscribe();
    ((this as any)._ro as ResizeObserver | undefined)?.disconnect();
    window.removeEventListener('pointermove', this.onWindowPointerMove);
    window.removeEventListener('pointerup', this.onWindowPointerUp);
    this.meshes.forEach((m) => m.dispose());
    this.dhLayers.forEach((d) => d.clear());
    this.blockLocal.dispose();
    this.blockEmas.dispose();
    this.controls.dispose();
    this.renderer.dispose();
    this.renderer.domElement.remove();
    this.labelEls.forEach((el) => el.remove());
  }
}
